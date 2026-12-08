from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    from backend.app.codegen.models import CheckResult
    from backend.app.codegen.validators.common import run_timed_check, skipped_check, truncate_output
    from backend.app.ingest import find_python_files
    from backend.app.metrics import compute_repo_metrics
    from backend.app.quality import compute_repo_quality
except ImportError:
    from app.codegen.models import CheckResult
    from app.codegen.validators.common import run_timed_check, skipped_check, truncate_output
    from app.ingest import find_python_files
    from app.metrics import compute_repo_metrics
    from app.quality import compute_repo_quality


def _smell_signature(smell: Dict[str, Any]) -> Tuple[str, str, str, str]:
    reason = str(smell.get("reason", ""))
    # Ignore line-number shifts in duplicate-code messages when comparing before vs after
    if smell.get("type") == "duplicate_code":
        reason = reason.split("with ")[0]
    return (
        str(smell.get("file", "")),
        str(smell.get("type", "")),
        str(smell.get("symbol") or ""),
        reason,
    )


def run_static_analysis_check(
    repo_id: str,
    repo_path: Path,
    workspace: Path,
    changed_files: List[str],
    baseline_quality: Optional[Dict[str, Any]] = None,
    baseline_cycles: Optional[List[List[str]]] = None,
    patched_cycles: Optional[List[List[str]]] = None,
) -> Tuple[CheckResult, Dict[str, Any]]:
    """
    Re-run existing quality.py rules on changed Python files in baseline repo_path vs
    patched workspace and report NEW smells introduced by the patch.
    """
    py_changed = [f for f in changed_files if f.lower().endswith(".py")]
    if not py_changed:
        res = skipped_check(
            "static_analysis",
            "AST quality rules currently support Python (.py) files only",
            files=changed_files,
        )
        return res, {"skipped": True, "new_smells": [], "resolved_smells": []}

    delta_holder: Dict[str, Any] = {"new_smells": [], "resolved_smells": []}

    def _exec() -> CheckResult:
        # Always compute baseline directly with the same quality.py engine & parser
        # so deltas are strictly apples-to-apples with the patched workspace.
        base_py = find_python_files(repo_path)
        base_metrics = compute_repo_metrics(repo_path, base_py)
        base_rep = compute_repo_quality(
            repo_path,
            base_py,
            metrics=base_metrics,
            circular_dependencies=baseline_cycles or [],
            repo_id=repo_id,
        )
        before_files_map = {f["file"]: f for f in base_rep.get("files", [])}

        # Compute patched workspace quality
        after_py = find_python_files(workspace)
        after_metrics = compute_repo_metrics(workspace, after_py)
        after_rep = compute_repo_quality(
            workspace,
            after_py,
            metrics=after_metrics,
            circular_dependencies=patched_cycles if patched_cycles is not None else (baseline_cycles or []),
            repo_id=repo_id,
        )
        after_files_map = {f["file"]: f for f in after_rep.get("files", [])}

        new_smells: List[Dict[str, Any]] = []
        resolved_smells: List[Dict[str, Any]] = []
        debt_delta: Dict[str, Dict[str, Any]] = {}

        for f in py_changed:
            b_entry = before_files_map.get(f, {})
            a_entry = after_files_map.get(f, {})
            b_smells = b_entry.get("smells", [])
            a_smells = a_entry.get("smells", [])

            b_sigs = {_smell_signature(s) for s in b_smells}
            a_sigs = {_smell_signature(s) for s in a_smells}

            for s in a_smells:
                if _smell_signature(s) not in b_sigs:
                    new_smells.append(s)
            for s in b_smells:
                if _smell_signature(s) not in a_sigs:
                    resolved_smells.append(s)

            debt_delta[f] = {
                "before": b_entry.get("tech_debt_score", 0.0),
                "after": a_entry.get("tech_debt_score", 0.0),
                "smells_before": len(b_smells),
                "smells_after": len(a_smells),
            }

        delta_holder["new_smells"] = new_smells
        delta_holder["resolved_smells"] = resolved_smells
        delta_holder["debt_delta"] = debt_delta

        new_high = [s for s in new_smells if s.get("severity") == "High"]
        lines = [
            f"[{s.get('severity')}] {s.get('file')}:{s.get('line')} {s.get('type')} - {s.get('reason')}"
            for s in new_smells
        ]
        raw_out = truncate_output("\n".join(lines))

        if new_high:
            return CheckResult(
                name="static_analysis",
                status="failed",
                summary=f"Patch introduced {len(new_high)} new High-severity smell(s) ({len(new_smells)} new total)",
                reason=new_high[0].get("reason"),
                raw_output_truncated=raw_out,
                files=py_changed,
                details=delta_holder,
            )

        return CheckResult(
            name="static_analysis",
            status="passed",
            summary=(
                f"0 new High-severity smells ({len(new_smells)} new Medium/Low, "
                f"{len(resolved_smells)} resolved)"
            ),
            raw_output_truncated=raw_out,
            files=py_changed,
            details=delta_holder,
        )

    res = run_timed_check("static_analysis", py_changed, _exec)
    return res, delta_holder
