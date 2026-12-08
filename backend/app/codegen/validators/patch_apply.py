from pathlib import Path
from typing import Optional, Tuple

try:
    from backend.app.codegen.diff_utils import (
        check_diff_safety,
        dry_run_apply_patch,
        parse_unified_diff,
    )
    from backend.app.codegen.models import CheckResult
    from backend.app.codegen.validators.common import run_timed_check, truncate_output
except ImportError:
    from app.codegen.diff_utils import (
        check_diff_safety,
        dry_run_apply_patch,
        parse_unified_diff,
    )
    from app.codegen.models import CheckResult
    from app.codegen.validators.common import run_timed_check, truncate_output


def run_patch_apply_check(
    repo_path: Path,
    diff_text: str,
    max_files: int,
    max_diff_lines: int,
) -> Tuple[CheckResult, Optional[Path]]:
    """
    Validate diff safety rules, run `git apply --check`, and apply to a throwaway
    workspace copy. Returns (CheckResult, workspace_path_or_None).
    """
    parsed = parse_unified_diff(diff_text)
    files = parsed.get("files", [])
    workspace_holder: list[Optional[Path]] = [None]

    def _exec() -> CheckResult:
        violations = check_diff_safety(parsed, max_files=max_files, max_diff_lines=max_diff_lines)
        if violations:
            msg = "; ".join(violations)
            return CheckResult(
                name="patch_apply",
                status="failed",
                summary=f"Patch refused by safety/diff checks ({len(violations)} violation(s))",
                reason=msg,
                raw_output_truncated=truncate_output(msg),
                files=files,
            )

        ok, msg, ws = dry_run_apply_patch(
            repo_path=repo_path,
            diff_text=parsed["normalized_diff"],
            apply_changes=True,
        )
        workspace_holder[0] = ws
        if not ok:
            return CheckResult(
                name="patch_apply",
                status="failed",
                summary="Patch failed git apply --check on repository copy",
                reason=msg,
                raw_output_truncated=truncate_output(msg),
                files=files,
            )

        return CheckResult(
            name="patch_apply",
            status="passed",
            summary=(
                f"Applied cleanly to throwaway workspace ({len(files)} file(s), "
                f"+{parsed['added_lines']}/-{parsed['deleted_lines']} lines)"
            ),
            raw_output_truncated=truncate_output(msg),
            files=files,
            details={
                "added_lines": parsed["added_lines"],
                "deleted_lines": parsed["deleted_lines"],
                "changed_lines": parsed["changed_lines"],
                "hunks": parsed["hunks"],
            },
        )

    res = run_timed_check("patch_apply", files, _exec)
    return res, workspace_holder[0]
