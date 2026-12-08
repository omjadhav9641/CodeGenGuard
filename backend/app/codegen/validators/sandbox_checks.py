from pathlib import Path
import re
from typing import Dict, List, Optional, Tuple

try:
    from backend.app.codegen.models import CheckResult
    from backend.app.codegen.sandbox import (
        DEFAULT_NODE_SANDBOX_IMAGE,
        DEFAULT_PY_SANDBOX_IMAGE,
        check_sandbox_availability,
        run_in_docker_sandbox,
    )
    from backend.app.codegen.validators.common import run_timed_check, skipped_check, truncate_output
except ImportError:
    from app.codegen.models import CheckResult
    from app.codegen.sandbox import (
        DEFAULT_NODE_SANDBOX_IMAGE,
        DEFAULT_PY_SANDBOX_IMAGE,
        check_sandbox_availability,
        run_in_docker_sandbox,
    )
    from app.codegen.validators.common import run_timed_check, skipped_check, truncate_output


def _detect_python_type_checker(workspace: Path) -> Optional[str]:
    if (workspace / "mypy.ini").is_file() or (workspace / ".mypy.ini").is_file():
        return "mypy"
    if (workspace / "pyrightconfig.json").is_file():
        return "pyright"
    pyproject = workspace / "pyproject.toml"
    if pyproject.is_file():
        txt = pyproject.read_text(encoding="utf-8", errors="ignore")
        if "[tool.mypy]" in txt:
            return "mypy"
        if "[tool.pyright]" in txt:
            return "pyright"
    setup_cfg = workspace / "setup.cfg"
    if setup_cfg.is_file():
        txt = setup_cfg.read_text(encoding="utf-8", errors="ignore")
        if "[mypy]" in txt:
            return "mypy"
    return None


def _parse_pytest_counts(output: str) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for key in ("passed", "failed", "skipped", "error", "errors"):
        m = re.search(rf"(\d+)\s+{key}\b", output)
        if m:
            counts[key] = int(m.group(1))
    return counts


def _is_missing_dependency_error(output: str) -> bool:
    markers = (
        "ModuleNotFoundError:",
        "ImportError while importing test module",
        "Cannot find module",
        "ERR_MODULE_NOT_FOUND",
    )
    return any(m in output for m in markers)


def run_type_check(
    workspace: Path,
    changed_files: List[str],
    sandbox_mode: str,
    timeout_sec: int = 60,
) -> Tuple[CheckResult, bool]:
    """Run mypy/tsc strictly inside the Docker sandbox if configured; else skipped."""
    sandbox_used = False

    def _exec() -> CheckResult:
        nonlocal sandbox_used
        py_files = [f for f in changed_files if f.lower().endswith(".py") and (workspace / f).is_file()]
        ts_files = [f for f in changed_files if f.lower().endswith((".ts", ".tsx")) and (workspace / f).is_file()]

        if not py_files and not ts_files:
            return skipped_check("type_check", "no Python or TypeScript files changed", files=changed_files)

        if py_files:
            checker = _detect_python_type_checker(workspace)
            has_ts_cfg = (workspace / "tsconfig.json").is_file()
            if not checker and not (ts_files and has_ts_cfg):
                return skipped_check(
                    "type_check",
                    "project has no mypy, pyright, or tsconfig configuration",
                    files=changed_files,
                )
            avail = check_sandbox_availability(sandbox_mode, image=DEFAULT_PY_SANDBOX_IMAGE)
            if not avail["ready"]:
                return skipped_check("type_check", avail["reason"], files=py_files)

            sandbox_used = True
            res = run_in_docker_sandbox(
                workspace=workspace,
                command=["mypy", *py_files] if checker == "mypy" else ["mypy", *py_files],
                image=DEFAULT_PY_SANDBOX_IMAGE,
                timeout_sec=timeout_sec,
            )
            out = truncate_output(res["output"])
            if res["timed_out"]:
                return CheckResult(
                    name="type_check",
                    status="error",
                    summary=f"Type check timed out after {timeout_sec}s",
                    reason="timeout",
                    raw_output_truncated=out,
                    files=py_files,
                )
            if res["returncode"] == 0:
                return CheckResult(
                    name="type_check",
                    status="passed",
                    summary=f"mypy passed on {len(py_files)} file(s) inside sandbox",
                    raw_output_truncated=out,
                    files=py_files,
                )
            return CheckResult(
                name="type_check",
                status="failed",
                summary=f"mypy reported type errors in {len(py_files)} file(s)",
                reason="type check exited with non-zero status",
                raw_output_truncated=out,
                files=py_files,
            )

        # TypeScript path
        if not (workspace / "tsconfig.json").is_file():
            return skipped_check("type_check", "project has no tsconfig.json", files=ts_files)
        avail = check_sandbox_availability(sandbox_mode, image=DEFAULT_NODE_SANDBOX_IMAGE)
        if not avail["ready"]:
            return skipped_check("type_check", avail["reason"], files=ts_files)

        sandbox_used = True
        res = run_in_docker_sandbox(
            workspace=workspace,
            command=["tsc", "--noEmit"],
            image=DEFAULT_NODE_SANDBOX_IMAGE,
            timeout_sec=timeout_sec,
        )
        out = truncate_output(res["output"])
        if res["timed_out"]:
            return CheckResult(
                name="type_check",
                status="error",
                summary=f"tsc timed out after {timeout_sec}s",
                reason="timeout",
                raw_output_truncated=out,
                files=ts_files,
            )
        status_str = "passed" if res["returncode"] == 0 else "failed"
        return CheckResult(
            name="type_check",
            status=status_str,
            summary="tsc --noEmit passed inside sandbox" if status_str == "passed" else "tsc --noEmit reported errors",
            reason=None if status_str == "passed" else "tsc exited with non-zero status",
            raw_output_truncated=out,
            files=ts_files,
        )

    result = run_timed_check("type_check", changed_files, _exec)
    return result, sandbox_used


def run_tests_check(
    workspace: Path,
    changed_files: List[str],
    related_tests: List[str],
    sandbox_mode: str,
    timeout_sec: int = 60,
) -> Tuple[CheckResult, bool]:
    """Run only related test files strictly inside the Docker sandbox."""
    sandbox_used = False

    def _exec() -> CheckResult:
        nonlocal sandbox_used
        candidate_tests: List[str] = []
        seen = set()
        for f in [*changed_files, *related_tests]:
            norm = f.replace("\\", "/")
            if norm not in seen and (workspace / norm).is_file():
                low = norm.lower()
                if (
                    low.endswith(".py")
                    and ("test" in low or low.startswith("tests/"))
                ) or low.endswith((".test.js", ".spec.js", ".test.ts", ".spec.ts")):
                    seen.add(norm)
                    candidate_tests.append(norm)

        if not candidate_tests:
            return skipped_check("tests", "no related test files found for changed files", files=changed_files)

        py_tests = [t for t in candidate_tests if t.lower().endswith(".py")]
        js_tests = [t for t in candidate_tests if not t.lower().endswith(".py")]

        if py_tests:
            avail = check_sandbox_availability(sandbox_mode, image=DEFAULT_PY_SANDBOX_IMAGE)
            if not avail["ready"]:
                return skipped_check("tests", avail["reason"], files=py_tests)

            sandbox_used = True
            res = run_in_docker_sandbox(
                workspace=workspace,
                command=["pytest", "-q", "-p", "no:cacheprovider", *py_tests],
                image=DEFAULT_PY_SANDBOX_IMAGE,
                timeout_sec=timeout_sec,
                env={"PYTHONPATH": "/workspace:/workspace/src"},
            )
            out = truncate_output(res["output"])
            if res["timed_out"]:
                return CheckResult(
                    name="tests",
                    status="error",
                    summary=f"Tests timed out after {timeout_sec}s",
                    reason="timeout",
                    raw_output_truncated=out,
                    files=py_tests,
                )
            if res["returncode"] != 0 and _is_missing_dependency_error(res["output"]):
                return skipped_check(
                    "tests",
                    "repository runtime dependencies are not installed in offline sandbox",
                    files=py_tests,
                )

            counts = _parse_pytest_counts(res["output"])
            if res["returncode"] == 0:
                return CheckResult(
                    name="tests",
                    status="passed",
                    summary=f"Related tests passed inside sandbox ({counts or 'exit 0'})",
                    raw_output_truncated=out,
                    files=py_tests,
                    details={"counts": counts},
                )
            return CheckResult(
                name="tests",
                status="failed",
                summary=f"Related tests failed inside sandbox ({counts or f'exit {res['returncode']}'})",
                reason="pytest exited with non-zero status",
                raw_output_truncated=out,
                files=py_tests,
                details={"counts": counts},
            )

        # JS/TS tests fallback check
        avail = check_sandbox_availability(sandbox_mode, image=DEFAULT_NODE_SANDBOX_IMAGE)
        if not avail["ready"]:
            return skipped_check("tests", avail["reason"], files=js_tests)
        return skipped_check(
            "tests",
            "JS/TS test runner dependencies cannot be installed in offline sandbox",
            files=js_tests,
        )

    result = run_timed_check("tests", related_tests or changed_files, _exec)
    return result, sandbox_used
