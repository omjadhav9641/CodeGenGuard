import time
from typing import Any, Callable, Dict, List, Optional

try:
    from backend.app.codegen.models import CheckResult
except ImportError:
    from app.codegen.models import CheckResult

MAX_RAW_OUTPUT_CHARS = 4000


def truncate_output(text: str, limit: int = MAX_RAW_OUTPUT_CHARS) -> str:
    """Truncate validator stdout/stderr cleanly to avoid bloated payloads."""
    val = (text or "").strip()
    if len(val) <= limit:
        return val
    return val[: limit - 22].rstrip() + "\n... [output truncated]"


def skipped_check(
    name: str,
    reason: str,
    files: Optional[List[str]] = None,
    duration_sec: float = 0.0,
) -> CheckResult:
    """Create a standardized skipped CheckResult with an explicit reason."""
    return CheckResult(
        name=name,
        status="skipped",
        duration_sec=round(duration_sec, 4),
        summary=f"Skipped: {reason}",
        reason=reason,
        files=files or [],
    )


def run_timed_check(name: str, files: List[str], fn: Callable[[], CheckResult]) -> CheckResult:
    """Execute a validator function safely, measuring duration and catching unexpected errors."""
    t0 = time.perf_counter()
    try:
        res = fn()
        res.duration_sec = round(time.perf_counter() - t0, 4)
        return res
    except Exception as exc:
        return CheckResult(
            name=name,
            status="error",
            duration_sec=round(time.perf_counter() - t0, 4),
            summary=f"Validator error: {type(exc).__name__}",
            reason=str(exc),
            raw_output_truncated=truncate_output(f"{type(exc).__name__}: {exc}"),
            files=files,
        )
