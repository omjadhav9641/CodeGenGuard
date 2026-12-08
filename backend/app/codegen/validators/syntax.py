from pathlib import Path
from typing import List

try:
    from backend.app.codegen.models import CheckResult
    from backend.app.codegen.validators.common import run_timed_check, skipped_check, truncate_output
    from backend.app.config import get_parser_backend
    from backend.app.parsers import get_parser
except ImportError:
    from app.codegen.models import CheckResult
    from app.codegen.validators.common import run_timed_check, skipped_check, truncate_output
    from app.config import get_parser_backend
    from app.parsers import get_parser


def run_syntax_check(workspace: Path, changed_files: List[str]) -> CheckResult:
    """Parse every modified/added file in the patched workspace using existing CodeParser."""
    def _exec() -> CheckResult:
        active_backend = get_parser_backend()
        ts_parser = get_parser("treesitter")
        supported_exts = set(ts_parser.supported_extensions())

        checked: List[str] = []
        skipped_exts: List[str] = []
        errors: List[str] = []

        for rel in changed_files:
            full = workspace / rel
            if not full.is_file():
                continue  # Deleted file
            ext = full.suffix.lower()
            if ext not in supported_exts:
                skipped_exts.append(rel)
                continue

            parser = get_parser("treesitter" if (active_backend == "treesitter" or ext != ".py") else "ast")
            parsed = parser.parse_file(full, rel)
            checked.append(rel)
            if parsed.get("parse_failed"):
                errors.append(f"{rel}: {parsed.get('error') or 'syntax error'}")

        if not checked:
            return skipped_check(
                "syntax",
                "no changed files use a supported parser extension",
                files=changed_files,
            )

        if errors:
            joined = "\n".join(errors)
            return CheckResult(
                name="syntax",
                status="failed",
                summary=f"Syntax errors in {len(errors)} of {len(checked)} checked file(s)",
                reason=errors[0],
                raw_output_truncated=truncate_output(joined),
                files=checked,
                details={"errors": errors},
            )

        return CheckResult(
            name="syntax",
            status="passed",
            summary=f"Parsed {len(checked)} changed file(s) without syntax errors",
            files=checked,
            details={"skipped_unsupported": skipped_exts},
        )

    return run_timed_check("syntax", changed_files, _exec)
