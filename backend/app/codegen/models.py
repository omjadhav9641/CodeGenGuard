from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


class ChangeRequest(BaseModel):
    """Developer request for a repository code change proposal."""

    request: str = Field(..., min_length=1, description="Natural-language change request")
    target_files: List[str] = Field(
        default_factory=list,
        description="Optional relative file paths the developer wants to focus on",
    )
    max_files: Optional[int] = Field(default=None, ge=1, le=20)
    max_diff_lines: Optional[int] = Field(default=None, ge=10, le=2000)


class ContextSnippet(BaseModel):
    """Redacted code or analysis snippet retrieved for LLM grounding."""

    file: str
    lines: str
    type: str
    symbol: Optional[str] = None
    score: Optional[float] = None
    text: str


class RetrievedContext(BaseModel):
    """Structured and RAG context assembled for code generation."""

    repo_id: str
    request: str
    relevant_files: List[Dict[str, Any]] = Field(default_factory=list)
    snippets: List[ContextSnippet] = Field(default_factory=list)
    dependents: Dict[str, Any] = Field(default_factory=dict)
    related_tests: List[str] = Field(default_factory=list)
    style_hints: List[Dict[str, Any]] = Field(default_factory=list)
    risk_summary: Dict[str, Any] = Field(default_factory=dict)
    quality_summary: Dict[str, Any] = Field(default_factory=dict)
    git_summary: Dict[str, Any] = Field(default_factory=dict)
    sources: List[Dict[str, str]] = Field(default_factory=list)
    total_chars: int = 0
    budget_chars: int = 10000
    redacted: bool = True


class CheckResult(BaseModel):
    """Result of a single isolated validation check."""

    name: str
    status: Literal["passed", "failed", "skipped", "error"]
    duration_sec: float = 0.0
    summary: str
    reason: Optional[str] = None
    raw_output_truncated: str = ""
    files: List[str] = Field(default_factory=list)
    details: Dict[str, Any] = Field(default_factory=dict)


class ValidationReport(BaseModel):
    """Aggregated validation report across all executed/skipped checks."""

    proposal_id: str
    revision: int = 1
    overall_status: Literal[
        "all executed checks passed",
        "some checks failed",
        "some checks skipped",
    ]
    checks: List[CheckResult] = Field(default_factory=list)
    changed_files: List[str] = Field(default_factory=list)
    impact_delta: Dict[str, Any] = Field(default_factory=dict)
    quality_delta: Dict[str, Any] = Field(default_factory=dict)
    sandbox_used: bool = False
    disclaimer: str = (
        "Passing checks does not guarantee the code is correct or secure. Review before using."
    )
    validated_at: str = Field(default_factory=utc_now_iso)


class Proposal(BaseModel):
    """Stored code-change proposal, diff, revision history, and validation state."""

    proposal_id: str
    repo_id: str
    request: str
    target_files: List[str] = Field(default_factory=list)
    diff: str = ""
    explanation: str = ""
    assumptions: List[str] = Field(default_factory=list)
    changed_files: List[str] = Field(default_factory=list)
    diff_stats: Dict[str, int] = Field(default_factory=dict)
    context_sources: List[Dict[str, str]] = Field(default_factory=list)
    attempts: List[Dict[str, Any]] = Field(default_factory=list)
    model_used: Optional[str] = None
    provider_used: Optional[str] = None
    status: Literal[
        "proposed",
        "validated",
        "accepted",
        "rejected",
        "edited",
        "invalid",
    ] = "proposed"
    revision: int = 1
    revisions: List[Dict[str, Any]] = Field(default_factory=list)
    validation: Optional[ValidationReport] = None
    decisions: List[Dict[str, Any]] = Field(default_factory=list)
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)


class ReviewDecision(BaseModel):
    """Developer review action on a proposal."""

    action: Literal["accept", "reject", "edit"]
    edited_diff: Optional[str] = None
    note: str = ""
    create_branch: bool = False
    apply_to_working_copy: bool = False


class CodegenStatusResponse(BaseModel):
    """Availability status of the codegen module, validator tools, and sandbox."""

    enabled: bool
    config: Dict[str, Any]
    validators: Dict[str, Dict[str, Any]]
    sandbox: Dict[str, Any]
