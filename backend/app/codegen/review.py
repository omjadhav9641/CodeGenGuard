from pathlib import Path
import shutil
import subprocess
from typing import Any, Dict, List, Optional

try:
    from backend.app.codegen.context import _resolve_repo_path
    from backend.app.codegen.diff_utils import (
        check_diff_safety,
        copy_repo_to_temp,
        dry_run_apply_patch,
        normalize_unified_diff,
        parse_unified_diff,
    )
    from backend.app.codegen.models import Proposal, ReviewDecision, utc_now_iso
    from backend.app.codegen.store import CodegenStore
    from backend.app.codegen.validators import validate_proposal_diff
    from backend.app.config import get_codegen_max_diff_lines, get_codegen_max_files
    from backend.app.storage import get_result_store
except ImportError:
    from app.codegen.context import _resolve_repo_path
    from app.codegen.diff_utils import (
        check_diff_safety,
        copy_repo_to_temp,
        dry_run_apply_patch,
        normalize_unified_diff,
        parse_unified_diff,
    )
    from app.codegen.models import Proposal, ReviewDecision, utc_now_iso
    from app.codegen.store import CodegenStore
    from app.codegen.validators import validate_proposal_diff
    from app.config import get_codegen_max_diff_lines, get_codegen_max_files
    from app.storage import get_result_store


def _build_summary_markdown(proposal: Proposal, note: str, artifacts: Dict[str, Any]) -> str:
    lines: List[str] = [
        f"# CodeGenGuard Proposal Summary: `{proposal.proposal_id}`",
        "",
        f"- **Repository:** `{proposal.repo_id}`",
        f"- **Revision:** {proposal.revision}",
        f"- **Status:** {proposal.status}",
        f"- **Request:** {proposal.request}",
        f"- **Explanation:** {proposal.explanation or 'N/A'}",
        f"- **Changed Files:** {', '.join(f'`{f}`' for f in proposal.changed_files) or 'None'}",
    ]
    if note:
        lines.append(f"- **Review Note:** {note}")
    if proposal.validation:
        lines.append(f"- **Validation Overall:** `{proposal.validation.overall_status}`")
        lines.append("")
        lines.append("## Validation Checks")
        for c in proposal.validation.checks:
            lines.append(f"- **{c.name}**: `{c.status}` ({c.duration_sec}s) — {c.summary}")
    if artifacts:
        lines.append("")
        lines.append("## Exported Artifacts")
        for k, v in artifacts.items():
            if v is not None:
                lines.append(f"- **{k}:** `{v}`")
    lines.append("")
    lines.append(
        "> Notice: Passing checks does not guarantee the code is correct or secure. Review before using."
    )
    return "\n".join(lines) + "\n"


def _create_branch_in_repo_copy(
    repo_path: Path,
    dest_dir: Path,
    branch_name: str,
    patch_path: Path,
    commit_msg: str,
) -> Dict[str, Any]:
    """
    Create an isolated copy of repo_path under dest_dir, checkout a new local branch,
    apply patch_path, and commit locally (never pushes to any remote and never
    modifies repo_path).
    """
    if dest_dir.exists():
        shutil.rmtree(dest_dir, ignore_errors=True)
    dest_dir.parent.mkdir(parents=True, exist_ok=True)

    tmp_ws = copy_repo_to_temp(repo_path, include_git=True)
    try:
        shutil.move(str(tmp_ws), str(dest_dir))
    finally:
        if tmp_ws.parent.exists():
            shutil.rmtree(tmp_ws.parent, ignore_errors=True)

    if not (dest_dir / ".git").is_dir():
        subprocess.run(["git", "-C", str(dest_dir), "init"], check=True, capture_output=True, text=True)
        subprocess.run(["git", "-C", str(dest_dir), "add", "-A"], check=True, capture_output=True, text=True)
        subprocess.run(
            [
                "git",
                "-C",
                str(dest_dir),
                "-c",
                "user.name=CodeGenGuard",
                "-c",
                "user.email=codegenguard@local",
                "commit",
                "-m",
                "Baseline snapshot",
            ],
            check=True,
            capture_output=True,
            text=True,
        )

    subprocess.run(
        ["git", "-C", str(dest_dir), "checkout", "-B", branch_name],
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["git", "-C", str(dest_dir), "apply", str(patch_path)],
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["git", "-C", str(dest_dir), "add", "-A"],
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        [
            "git",
            "-C",
            str(dest_dir),
            "-c",
            "user.name=CodeGenGuard",
            "-c",
            "user.email=codegenguard@local",
            "commit",
            "-m",
            commit_msg,
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    sha_proc = subprocess.run(
        ["git", "-C", str(dest_dir), "rev-parse", "--short", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    )
    return {
        "branch_copy_dir": str(dest_dir),
        "branch_name": branch_name,
        "commit_sha": sha_proc.stdout.strip(),
        "pushed": False,
    }


def _apply_to_working_copy_explicit(repo_path: Path, diff_text: str) -> None:
    """Explicitly apply a verified patch to repo_path only when developer confirmed."""
    norm = normalize_unified_diff(diff_text)
    tmp_patch = repo_path / ".codegenguard_tmp.patch"
    try:
        tmp_patch.write_text(norm, encoding="utf-8", newline="\n")
        chk = subprocess.run(
            ["git", "-C", str(repo_path), "apply", "--check", str(tmp_patch)],
            capture_output=True,
            text=True,
            timeout=20,
        )
        if chk.returncode != 0:
            raise ValueError((chk.stderr or chk.stdout or "git apply --check failed").strip())
        app = subprocess.run(
            ["git", "-C", str(repo_path), "apply", str(tmp_patch)],
            capture_output=True,
            text=True,
            timeout=20,
        )
        if app.returncode != 0:
            raise ValueError((app.stderr or app.stdout or "git apply failed").strip())
    finally:
        if tmp_patch.exists():
            tmp_patch.unlink()


def handle_review_decision(
    repo_id: str,
    proposal_id: str,
    decision: ReviewDecision,
    data_dir: Path,
) -> Proposal:
    """
    Process developer review decision (`accept`, `reject`, or `edit`) on a proposal.
    - `edit`: validates edited diff, increments revision, re-runs full validation.
    - `reject`: marks rejected and logs decision.
    - `accept`: exports `.patch`, summary markdown, and optional local branch in a copy
      of the repository (never pushes and never modifies original clone unless
      `apply_to_working_copy=True` is explicitly confirmed).
    """
    store = CodegenStore(data_dir)
    proposal: Optional[Proposal] = store.get_proposal(repo_id, proposal_id)
    if proposal is None:
        raise FileNotFoundError(f"Proposal '{proposal_id}' not found for repository '{repo_id}'.")

    status_data = get_result_store(data_dir).get_status(repo_id)
    repo_path = _resolve_repo_path(repo_id, data_dir, status_data)
    now_iso = utc_now_iso()

    if decision.action == "edit":
        raw_edited = decision.edited_diff or ""
        parsed = parse_unified_diff(raw_edited)
        violations = check_diff_safety(
            parsed,
            max_files=get_codegen_max_files(),
            max_diff_lines=get_codegen_max_diff_lines(),
        )
        if violations:
            raise ValueError("Edited diff refused: " + "; ".join(violations))
        if repo_path is None or not repo_path.is_dir():
            raise FileNotFoundError(f"Repository checkout for '{repo_id}' is unavailable.")

        ok, msg, _ = dry_run_apply_patch(repo_path, parsed["normalized_diff"], apply_changes=False)
        if not ok:
            raise ValueError(f"Edited diff does not apply cleanly: {msg}")

        next_rev = proposal.revision + 1
        proposal.revision = next_rev
        proposal.diff = parsed["normalized_diff"]
        proposal.changed_files = parsed["files"]
        proposal.diff_stats = {
            "added_lines": int(parsed["added_lines"]),
            "deleted_lines": int(parsed["deleted_lines"]),
            "changed_lines": int(parsed["changed_lines"]),
            "hunks": int(parsed["hunks"]),
        }
        proposal.status = "edited"
        proposal.revisions.append(
            {
                "revision": next_rev,
                "diff": proposal.diff,
                "changed_files": proposal.changed_files,
                "source": "developer_edit",
                "note": decision.note,
                "timestamp": now_iso,
            }
        )

        # Re-validate edited diff automatically
        report = validate_proposal_diff(
            repo_id=repo_id,
            proposal_id=proposal_id,
            diff_text=proposal.diff,
            request_text=proposal.request,
            data_dir=data_dir,
            revision=next_rev,
        )
        proposal.validation = report
        proposal.status = "validated"

        dec_entry = {
            "action": "edit",
            "revision": next_rev,
            "note": decision.note,
            "validation_status": report.overall_status,
            "timestamp": now_iso,
        }
        proposal.decisions.append(dec_entry)
        store.save_proposal(proposal)
        store.append_decision_log(repo_id, {"proposal_id": proposal_id, **dec_entry})
        return proposal

    if decision.action == "reject":
        proposal.status = "rejected"
        dec_entry = {
            "action": "reject",
            "revision": proposal.revision,
            "note": decision.note,
            "timestamp": now_iso,
        }
        proposal.decisions.append(dec_entry)
        store.save_proposal(proposal)
        store.append_decision_log(repo_id, {"proposal_id": proposal_id, **dec_entry})
        return proposal

    # action == "accept"
    parsed = parse_unified_diff(proposal.diff)
    violations = check_diff_safety(
        parsed,
        max_files=get_codegen_max_files(),
        max_diff_lines=get_codegen_max_diff_lines(),
    )
    if violations:
        raise ValueError("Cannot accept invalid/unsafe proposal: " + "; ".join(violations))

    exports_dir = store.exports_dir(repo_id)
    exports_dir.mkdir(parents=True, exist_ok=True)
    patch_file = exports_dir / f"{proposal_id}_r{proposal.revision}.patch"
    summary_file = exports_dir / f"{proposal_id}_r{proposal.revision}_summary.md"

    patch_file.write_text(parsed["normalized_diff"], encoding="utf-8", newline="\n")
    artifacts: Dict[str, Any] = {
        "patch_file": str(patch_file),
        "summary_file": str(summary_file),
        "applied_to_working_copy": False,
    }

    if decision.create_branch:
        if repo_path is None or not repo_path.is_dir():
            raise FileNotFoundError(f"Repository checkout for '{repo_id}' is unavailable for branch creation.")
        branch_name = f"codegenguard/{proposal_id}-r{proposal.revision}"
        branch_dir = exports_dir / f"{proposal_id}_r{proposal.revision}_branch_copy"
        branch_info = _create_branch_in_repo_copy(
            repo_path=repo_path,
            dest_dir=branch_dir,
            branch_name=branch_name,
            patch_path=patch_file,
            commit_msg=f"CodeGenGuard: {proposal.request[:72]}",
        )
        artifacts.update(branch_info)

    if decision.apply_to_working_copy:
        if repo_path is None or not repo_path.is_dir():
            raise FileNotFoundError(f"Repository checkout for '{repo_id}' is unavailable.")
        _apply_to_working_copy_explicit(repo_path, parsed["normalized_diff"])
        artifacts["applied_to_working_copy"] = True

    proposal.status = "accepted"
    summary_file.write_text(_build_summary_markdown(proposal, decision.note, artifacts), encoding="utf-8")

    dec_entry = {
        "action": "accept",
        "revision": proposal.revision,
        "note": decision.note,
        "artifacts": artifacts,
        "timestamp": now_iso,
    }
    proposal.decisions.append(dec_entry)
    store.save_proposal(proposal)
    store.append_decision_log(repo_id, {"proposal_id": proposal_id, **dec_entry})
    return proposal
