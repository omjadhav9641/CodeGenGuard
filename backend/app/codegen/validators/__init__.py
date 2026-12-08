from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

try:
    from backend.app.codegen.context import _resolve_repo_path, retrieve_codegen_context
    from backend.app.codegen.diff_utils import cleanup_temp_workspace, parse_unified_diff
    from backend.app.codegen.models import (
        ChangeRequest,
        CheckResult,
        Proposal,
        ValidationReport,
        utc_now_iso,
    )
    from backend.app.codegen.store import CodegenStore
    from backend.app.codegen.validators.common import skipped_check
    from backend.app.codegen.validators.impact_risk import run_impact_risk_check
    from backend.app.codegen.validators.lint import run_lint_check
    from backend.app.codegen.validators.patch_apply import run_patch_apply_check
    from backend.app.codegen.validators.sandbox_checks import run_tests_check, run_type_check
    from backend.app.codegen.validators.static_analysis import run_static_analysis_check
    from backend.app.codegen.validators.syntax import run_syntax_check
    from backend.app.config import (
        get_codegen_check_timeout_sec,
        get_codegen_max_diff_lines,
        get_codegen_max_files,
        get_codegen_sandbox_mode,
    )
    from backend.app.storage import get_graph_store, get_result_store
except ImportError:
    from app.codegen.context import _resolve_repo_path, retrieve_codegen_context
    from app.codegen.diff_utils import cleanup_temp_workspace, parse_unified_diff
    from app.codegen.models import (
        ChangeRequest,
        CheckResult,
        Proposal,
        ValidationReport,
        utc_now_iso,
    )
    from app.codegen.store import CodegenStore
    from app.codegen.validators.common import skipped_check
    from app.codegen.validators.impact_risk import run_impact_risk_check
    from app.codegen.validators.lint import run_lint_check
    from app.codegen.validators.patch_apply import run_patch_apply_check
    from app.codegen.validators.sandbox_checks import run_tests_check, run_type_check
    from app.codegen.validators.static_analysis import run_static_analysis_check
    from app.codegen.validators.syntax import run_syntax_check
    from app.config import (
        get_codegen_check_timeout_sec,
        get_codegen_max_diff_lines,
        get_codegen_max_files,
        get_codegen_sandbox_mode,
    )
    from app.storage import get_graph_store, get_result_store


def compute_overall_status(
    checks: List[CheckResult],
) -> Literal["all executed checks passed", "some checks failed", "some checks skipped"]:
    """Compute honest overall summary status without claiming correctness or safety."""
    if any(c.status in ("failed", "error") for c in checks):
        return "some checks failed"
    if any(c.status == "skipped" for c in checks):
        return "some checks skipped"
    return "all executed checks passed"


def validate_proposal_diff(
    repo_id: str,
    proposal_id: str,
    diff_text: str,
    request_text: str,
    data_dir: Path,
    revision: int = 1,
    related_tests: Optional[List[str]] = None,
) -> ValidationReport:
    """
    Execute all 7 isolated validation checks against a throwaway copy of the repository.
    Never mutates the original repository or core stores.
    """
    result_store = get_result_store(data_dir)
    graph_store = get_graph_store(data_dir)
    status_data = result_store.get_status(repo_id)
    repo_path = _resolve_repo_path(repo_id, data_dir, status_data)
    if repo_path is None or not repo_path.is_dir():
        raise FileNotFoundError(f"Repository checkout for '{repo_id}' is unavailable for validation.")

    max_files = get_codegen_max_files()
    max_lines = get_codegen_max_diff_lines()
    sandbox_mode = get_codegen_sandbox_mode()
    timeout_sec = get_codegen_check_timeout_sec()

    parsed_diff = parse_unified_diff(diff_text)
    changed_files = parsed_diff.get("files", [])

    checks: List[CheckResult] = []
    impact_delta: Dict[str, Any] = {}
    quality_delta: Dict[str, Any] = {}
    sandbox_used = False
    workspace: Optional[Path] = None

    try:
        # 1. patch_apply (safety + git apply --check + apply to throwaway copy)
        apply_res, workspace = run_patch_apply_check(
            repo_path=repo_path,
            diff_text=diff_text,
            max_files=max_files,
            max_diff_lines=max_lines,
        )
        checks.append(apply_res)

        if apply_res.status != "passed" or workspace is None:
            skip_reason = "patch_apply failed; patched workspace unavailable"
            for name in ("syntax", "lint", "static_analysis", "impact_risk", "type_check", "tests"):
                checks.append(skipped_check(name, skip_reason, files=changed_files))
        else:
            # 2. syntax
            checks.append(run_syntax_check(workspace, changed_files))

            # 3. lint
            checks.append(run_lint_check(workspace, changed_files, timeout_sec=timeout_sec))

            # Baseline artifacts (pure reads)
            baseline_risk = result_store.get_risk_results(repo_id)
            baseline_git = result_store.get_git_stats(repo_id)
            baseline_graph = graph_store.get_graph(repo_id)
            baseline_quality = result_store.get_quality_report(repo_id)

            # 5 (run before 4 so patched circular dependencies feed static_analysis delta)
            impact_res, impact_delta = run_impact_risk_check(
                repo_path=repo_path,
                workspace=workspace,
                changed_files=changed_files,
                baseline_risk=baseline_risk,
                baseline_git=baseline_git,
                baseline_graph=baseline_graph,
            )

            # 4. static_analysis (quality.py delta)
            static_res, quality_delta = run_static_analysis_check(
                repo_id=repo_id,
                repo_path=repo_path,
                workspace=workspace,
                changed_files=changed_files,
                baseline_quality=baseline_quality,
                baseline_cycles=(baseline_graph or {}).get("circular_dependencies", []),
                patched_cycles=impact_delta.get("patched_cycles", []),
            )
            checks.append(static_res)
            checks.append(impact_res)

            # 6. type_check (sandboxed)
            type_res, tc_sandbox = run_type_check(
                workspace=workspace,
                changed_files=changed_files,
                sandbox_mode=sandbox_mode,
                timeout_sec=timeout_sec,
            )
            checks.append(type_res)
            sandbox_used = sandbox_used or tc_sandbox

            # 7. tests (sandboxed)
            resolved_tests = related_tests
            if resolved_tests is None:
                try:
                    ctx = retrieve_codegen_context(
                        repo_id=repo_id,
                        data_dir=data_dir,
                        change_request=ChangeRequest(
                            request=request_text or "validate patch",
                            target_files=changed_files,
                        ),
                    )
                    resolved_tests = ctx.related_tests
                except Exception:
                    resolved_tests = []

            tests_res, test_sandbox = run_tests_check(
                workspace=workspace,
                changed_files=changed_files,
                related_tests=resolved_tests or [],
                sandbox_mode=sandbox_mode,
                timeout_sec=timeout_sec,
            )
            checks.append(tests_res)
            sandbox_used = sandbox_used or test_sandbox
    finally:
        cleanup_temp_workspace(workspace)

    return ValidationReport(
        proposal_id=proposal_id,
        revision=revision,
        overall_status=compute_overall_status(checks),
        checks=checks,
        changed_files=changed_files,
        impact_delta=impact_delta,
        quality_delta=quality_delta,
        sandbox_used=sandbox_used,
        validated_at=utc_now_iso(),
    )


def validate_proposal(
    repo_id: str,
    proposal_id: str,
    data_dir: Path,
) -> ValidationReport:
    """Load a stored Proposal, validate its current diff, and persist the ValidationReport."""
    store = CodegenStore(data_dir)
    proposal: Optional[Proposal] = store.get_proposal(repo_id, proposal_id)
    if proposal is None:
        raise FileNotFoundError(f"Proposal '{proposal_id}' not found for repository '{repo_id}'.")

    report = validate_proposal_diff(
        repo_id=repo_id,
        proposal_id=proposal_id,
        diff_text=proposal.diff,
        request_text=proposal.request,
        data_dir=data_dir,
        revision=proposal.revision,
    )
    proposal.validation = report
    if proposal.status in ("proposed", "edited"):
        proposal.status = "validated"
    store.save_proposal(proposal)
    return report


__all__ = [
    "compute_overall_status",
    "validate_proposal",
    "validate_proposal_diff",
]
