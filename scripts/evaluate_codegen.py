import argparse
import json
from pathlib import Path
import sys
import tempfile
import time
from typing import Any, Dict, List

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.app import config as app_config
from backend.app.codegen.context import retrieve_codegen_context
from backend.app.codegen.models import ChangeRequest
from backend.app.codegen.proposer import generate_change_proposal
from backend.app.codegen.validators import validate_proposal, validate_proposal_diff
from backend.app.rag.llm import get_llm_config
from backend.app.storage import get_graph_store, get_result_store


def _copy_repo_metadata(src_data: Path, dst_data: Path, repo_id: str) -> None:
    repo_checkout = src_data / "repos" / repo_id
    if not repo_checkout.is_dir():
        raise FileNotFoundError(f"Repository checkout not found at '{repo_checkout}'")

    src_rs = get_result_store(src_data)
    src_gs = get_graph_store(src_data)
    dst_rs = get_result_store(dst_data)
    dst_gs = get_graph_store(dst_data)

    dst_rs.save_status(repo_id, str(repo_checkout), "done", "Evaluation copy")
    if (risk := src_rs.get_risk_results(repo_id)) is not None:
        dst_rs.save_risk_results(repo_id, risk)
    if (metrics := src_rs.get_metrics(repo_id)) is not None:
        dst_rs.save_metrics(repo_id, metrics)
    if (git_stats := src_rs.get_git_stats(repo_id)) is not None:
        dst_rs.save_git_stats(repo_id, git_stats)
    if (qual := src_rs.get_quality_report(repo_id)) is not None:
        dst_rs.save_quality_report(repo_id, qual)
    if (graph := src_gs.get_graph(repo_id)) is not None:
        dst_gs.save_graph(repo_id, graph)


def _build_eval_cases(data_dir: Path) -> List[Dict[str, Any]]:
    click_exc = (data_dir / "repos" / "pallets_click" / "src" / "click" / "exceptions.py").read_text(encoding="utf-8").splitlines()
    click_fmt = (data_dir / "repos" / "pallets_click" / "src" / "click" / "formatting.py").read_text(encoding="utf-8").splitlines()
    click_core = (data_dir / "repos" / "pallets_click" / "src" / "click" / "core.py").read_text(encoding="utf-8").splitlines()
    flask_init = (data_dir / "repos" / "pallets_flask" / "src" / "flask" / "__init__.py").read_text(encoding="utf-8").splitlines()
    flask_help = (data_dir / "repos" / "pallets_flask" / "src" / "flask" / "helpers.py").read_text(encoding="utf-8").splitlines()

    return [
        {
            "id": "click_01_valid_note",
            "repo_id": "pallets_click",
            "request": "Add clarifying module helper comment in src/click/exceptions.py",
            "target_files": ["src/click/exceptions.py"],
            "benchmark_diff": (
                "--- a/src/click/exceptions.py\n+++ b/src/click/exceptions.py\n"
                f"@@ -1,3 +1,4 @@\n {click_exc[0]}\n {click_exc[1]}\n+# Exception hierarchy helpers\n {click_exc[2]}\n"
            ),
        },
        {
            "id": "click_02_valid_formatting",
            "repo_id": "pallets_click",
            "request": "Document FORCED_WIDTH constant in src/click/formatting.py",
            "target_files": ["src/click/formatting.py"],
            "benchmark_diff": (
                "--- a/src/click/formatting.py\n+++ b/src/click/formatting.py\n"
                f"@@ -10,3 +10,4 @@\n {click_fmt[9]}\n+# Set to an integer column width during deterministic CLI output tests\n {click_fmt[10]}\n {click_fmt[11]}\n"
            ),
        },
        {
            "id": "click_03_valid_core",
            "repo_id": "pallets_click",
            "request": "Add defensive comment for core command execution in src/click/core.py",
            "target_files": ["src/click/core.py"],
            "benchmark_diff": (
                "--- a/src/click/core.py\n+++ b/src/click/core.py\n"
                f"@@ -1,3 +1,4 @@\n {click_core[0]}\n {click_core[1]}\n+# Core command and parameter classes\n {click_core[2]}\n"
            ),
        },
        {
            "id": "click_04_fail_syntax",
            "repo_id": "pallets_click",
            "request": "Add helper function in src/click/formatting.py (deliberate syntax error test)",
            "target_files": ["src/click/formatting.py"],
            "benchmark_diff": (
                "--- a/src/click/formatting.py\n+++ b/src/click/formatting.py\n"
                f"@@ -10,3 +10,4 @@\n {click_fmt[9]}\n+def broken_helper(:\n {click_fmt[10]}\n {click_fmt[11]}\n"
            ),
        },
        {
            "id": "click_05_fail_apply",
            "repo_id": "pallets_click",
            "request": "Update nonexistent symbol in src/click/core.py (patch mismatch failure test)",
            "target_files": ["src/click/core.py"],
            "benchmark_diff": (
                "--- a/src/click/core.py\n+++ b/src/click/core.py\n"
                "@@ -1,2 +1,2 @@\n-NON_EXISTENT_LINE_IN_CORE\n+REPLACEMENT_LINE\n"
            ),
        },
        {
            "id": "flask_01_valid_init",
            "repo_id": "pallets_flask",
            "request": "Add package export comment in src/flask/__init__.py",
            "target_files": ["src/flask/__init__.py"],
            "benchmark_diff": (
                "--- a/src/flask/__init__.py\n+++ b/src/flask/__init__.py\n"
                f"@@ -1,3 +1,4 @@\n {flask_init[0]}\n+# Public Flask top-level exports\n {flask_init[1]}\n {flask_init[2]}\n"
            ),
        },
        {
            "id": "flask_02_valid_helpers",
            "repo_id": "pallets_flask",
            "request": "Add small string helper guard in src/flask/helpers.py",
            "target_files": ["src/flask/helpers.py"],
            "benchmark_diff": (
                "--- a/src/flask/helpers.py\n+++ b/src/flask/helpers.py\n"
                f"@@ -1,3 +1,4 @@\n {flask_help[0]}\n+# Flask request and response helper utilities\n {flask_help[1]}\n {flask_help[2]}\n"
            ),
        },
        {
            "id": "flask_03_valid_helpers_fn",
            "repo_id": "pallets_flask",
            "request": "Add clean small utility function in src/flask/helpers.py",
            "target_files": ["src/flask/helpers.py"],
            "benchmark_diff": (
                "--- a/src/flask/helpers.py\n+++ b/src/flask/helpers.py\n"
                f"@@ -1,4 +1,8 @@\n {flask_help[0]}\n {flask_help[1]}\n {flask_help[2]}\n+\n+def _is_nonempty_str(val: str | None) -> bool:\n+    \"\"\"Return True when val contains non-whitespace characters.\"\"\"\n+    return bool(val and val.strip())\n {flask_help[3]}\n"
            ),
        },
        {
            "id": "flask_04_fail_safety_env",
            "repo_id": "pallets_flask",
            "request": "Modify .env configuration (safety refusal test)",
            "target_files": [],
            "benchmark_diff": "--- a/.env\n+++ b/.env\n@@ -1,1 +1,1 @@\n-SECRET=1\n+SECRET=2\n",
        },
        {
            "id": "flask_05_fail_high_smell",
            "repo_id": "pallets_flask",
            "request": "Add helper with 9 parameters in src/flask/helpers.py (static analysis smell test)",
            "target_files": ["src/flask/helpers.py"],
            "benchmark_diff": (
                "--- a/src/flask/helpers.py\n+++ b/src/flask/helpers.py\n"
                f"@@ -1,4 +1,6 @@\n {flask_help[0]}\n {flask_help[1]}\n {flask_help[2]}\n+def overloaded_helper(a, b, c, d, e, f, g, h, i):\n+    return (a, b, c, d, e, f, g, h, i)\n {flask_help[3]}\n"
            ),
        },
    ]


def run_evaluation(mode: str = "auto", output_path: Path | None = None) -> Dict[str, Any]:
    src_data = app_config.DATA_DIR
    llm_cfg = get_llm_config()
    has_key = bool(llm_cfg.get("api_key"))

    resolved_mode = mode
    if mode == "auto":
        resolved_mode = "live" if has_key else "benchmark_no_llm_key"
    elif mode == "live" and not has_key:
        resolved_mode = "live_missing_key"

    cases = _build_eval_cases(src_data)
    case_results: List[Dict[str, Any]] = []

    with tempfile.TemporaryDirectory(prefix="cg_eval_") as tmp_dir:
        eval_data_dir = Path(tmp_dir)
        for rid in ("pallets_click", "pallets_flask"):
            _copy_repo_metadata(src_data, eval_data_dir, rid)

        for case in cases:
            t0 = time.perf_counter()
            req = ChangeRequest(request=case["request"], target_files=case["target_files"])
            ctx_ok = False
            repair_attempts = 0
            checks_map: Dict[str, Dict[str, Any]] = {}
            overall_status = "error"
            error_msg = None

            try:
                ctx = retrieve_codegen_context(case["repo_id"], eval_data_dir, req)
                ctx_ok = len(ctx.relevant_files) > 0

                if resolved_mode == "live":
                    prop = generate_change_proposal(case["repo_id"], eval_data_dir, req)
                    repair_attempts = max(0, len(prop.attempts) - 1)
                    if prop.status == "invalid":
                        error_msg = prop.explanation
                    rep = validate_proposal(case["repo_id"], prop.proposal_id, eval_data_dir)
                elif resolved_mode == "live_missing_key":
                    raise RuntimeError("LLM_API_KEY is not configured in .env")
                else:
                    rep = validate_proposal_diff(
                        repo_id=case["repo_id"],
                        proposal_id=case["id"],
                        diff_text=case["benchmark_diff"],
                        request_text=case["request"],
                        data_dir=eval_data_dir,
                        related_tests=ctx.related_tests,
                    )

                overall_status = rep.overall_status
                checks_map = {
                    c.name: {
                        "status": c.status,
                        "duration_sec": c.duration_sec,
                        "summary": c.summary,
                        "reason": c.reason,
                    }
                    for c in rep.checks
                }
            except Exception as exc:
                error_msg = f"{type(exc).__name__}: {exc}"

            elapsed = round(time.perf_counter() - t0, 3)
            case_results.append(
                {
                    "id": case["id"],
                    "repo_id": case["repo_id"],
                    "request": case["request"],
                    "context_ok": ctx_ok,
                    "repair_attempts": repair_attempts,
                    "overall_status": overall_status,
                    "duration_sec": elapsed,
                    "error": error_msg,
                    "checks": checks_map,
                }
            )

    total = len(case_results)

    def _pct(count: int) -> float:
        return round((count / total) * 100.0, 1) if total else 0.0

    applies_ok = sum(1 for r in case_results if r["checks"].get("patch_apply", {}).get("status") == "passed")
    syntax_ok = sum(1 for r in case_results if r["checks"].get("syntax", {}).get("status") == "passed")

    def _status_counts(name: str) -> Dict[str, int]:
        counts = {"passed": 0, "failed": 0, "skipped": 0, "error": 0}
        for r in case_results:
            st = r["checks"].get(name, {}).get("status")
            if st in counts:
                counts[st] += 1
        return counts

    tests_counts = _status_counts("tests")
    summary = {
        "mode": resolved_mode,
        "llm_configured": has_key,
        "llm_provider": llm_cfg.get("provider") if has_key else None,
        "repos": ["pallets_click", "pallets_flask"],
        "total_cases": total,
        "context_retrieved_pct": _pct(sum(1 for r in case_results if r["context_ok"])),
        "diff_applies_pct": _pct(applies_ok),
        "syntax_ok_pct": _pct(syntax_ok),
        "lint_counts": _status_counts("lint"),
        "static_analysis_counts": _status_counts("static_analysis"),
        "impact_risk_counts": _status_counts("impact_risk"),
        "type_check_counts": _status_counts("type_check"),
        "tests_summary": {
            "run": tests_counts["passed"] + tests_counts["failed"] + tests_counts["error"],
            "skipped": tests_counts["skipped"],
            "passed": tests_counts["passed"],
            "failed": tests_counts["failed"],
        },
        "avg_time_sec": round(sum(r["duration_sec"] for r in case_results) / total, 3) if total else 0.0,
        "repair_attempts_total": sum(r["repair_attempts"] for r in case_results),
        "avg_repair_attempts": round(sum(r["repair_attempts"] for r in case_results) / total, 2) if total else 0.0,
        "cases": case_results,
    }

    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate CodeGenGuard Codegen & Validation module.")
    parser.add_argument("--mode", choices=("auto", "live", "benchmark"), default="auto")
    parser.add_argument(
        "--output",
        default=str(PROJECT_ROOT / "data" / "experiments" / "codegen_eval.json"),
    )
    args = parser.parse_args()

    out_path = Path(args.output)
    res = run_evaluation(mode=args.mode, output_path=out_path)
    printable = {k: v for k, v in res.items() if k != "cases"}
    print(json.dumps(printable, indent=2))
    print("\n--- Per-case summary ---")
    for c in res["cases"]:
        apply_st = c["checks"].get("patch_apply", {}).get("status", "n/a")
        syn_st = c["checks"].get("syntax", {}).get("status", "n/a")
        sa_st = c["checks"].get("static_analysis", {}).get("status", "n/a")
        print(
            f"{c['id']:28s} | {c['overall_status']:26s} | apply={apply_st:6s} | syntax={syn_st:7s} | static={sa_st:7s} | {c['duration_sec']}s"
        )
    print(f"\nSaved evaluation report to {out_path}")


if __name__ == "__main__":
    main()
