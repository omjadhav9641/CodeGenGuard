from pathlib import Path
import shutil
import subprocess
from typing import List

try:
    from backend.app.codegen.models import CheckResult
    from backend.app.codegen.validators.common import run_timed_check, skipped_check, truncate_output
except ImportError:
    from app.codegen.models import CheckResult
    from app.codegen.validators.common import run_timed_check, skipped_check, truncate_output

_JS_TS_EXTS = {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx"}
_ESLINT_CONFIG_NAMES = (
    ".eslintrc",
    ".eslintrc.js",
    ".eslintrc.cjs",
    ".eslintrc.json",
    ".eslintrc.yml",
    ".eslintrc.yaml",
    "eslint.config.js",
    "eslint.config.mjs",
    "eslint.config.cjs",
    "eslint.config.ts",
)


def _has_eslint_config(workspace: Path) -> bool:
    if any((workspace / name).is_file() for name in _ESLINT_CONFIG_NAMES):
        return True
    pkg = workspace / "package.json"
    if pkg.is_file():
        try:
            return '"eslintConfig"' in pkg.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            return False
    return False


def run_lint_check(
    workspace: Path,
    changed_files: List[str],
    timeout_sec: int = 60,
) -> CheckResult:
    """Run ruff (Python) and/or eslint (JS/TS) only if installed/configured; otherwise skipped."""
    def _exec() -> CheckResult:
        existing = [f for f in changed_files if (workspace / f).is_file()]
        py_files = [f for f in existing if f.lower().endswith(".py")]
        js_files = [f for f in existing if Path(f).suffix.lower() in _JS_TS_EXTS]

        outputs: List[str] = []
        skip_reasons: List[str] = []
        executed_files: List[str] = []
        any_failed = False

        if py_files:
            ruff_exe = shutil.which("ruff")
            if not ruff_exe:
                skip_reasons.append("'ruff' is not installed on host")
            else:
                proc = subprocess.run(
                    [ruff_exe, "check", *py_files],
                    cwd=str(workspace),
                    capture_output=True,
                    text=True,
                    timeout=timeout_sec,
                )
                executed_files.extend(py_files)
                out = "\n".join(p for p in (proc.stdout, proc.stderr) if p).strip()
                if out:
                    outputs.append(f"[ruff]\n{out}")
                if proc.returncode != 0:
                    any_failed = True

        if js_files:
            eslint_exe = shutil.which("eslint")
            if not eslint_exe:
                skip_reasons.append("'eslint' is not installed on host")
            elif not _has_eslint_config(workspace):
                skip_reasons.append("no ESLint configuration found in repository")
            else:
                proc = subprocess.run(
                    [eslint_exe, *js_files],
                    cwd=str(workspace),
                    capture_output=True,
                    text=True,
                    timeout=timeout_sec,
                )
                executed_files.extend(js_files)
                out = "\n".join(p for p in (proc.stdout, proc.stderr) if p).strip()
                if out:
                    outputs.append(f"[eslint]\n{out}")
                if proc.returncode != 0:
                    any_failed = True

        if not executed_files:
            reason = "; ".join(skip_reasons) or "no lintable changed files (.py/.js/.ts)"
            return skipped_check("lint", reason, files=changed_files)

        combined = truncate_output("\n\n".join(outputs))
        if any_failed:
            return CheckResult(
                name="lint",
                status="failed",
                summary=f"Lint check reported issues in {len(executed_files)} file(s)",
                reason="linter exited with non-zero status",
                raw_output_truncated=combined,
                files=executed_files,
                details={"partial_skips": skip_reasons},
            )

        return CheckResult(
            name="lint",
            status="passed",
            summary=f"Lint passed on {len(executed_files)} changed file(s)",
            raw_output_truncated=combined,
            files=executed_files,
            details={"partial_skips": skip_reasons},
        )

    return run_timed_check("lint", changed_files, _exec)
