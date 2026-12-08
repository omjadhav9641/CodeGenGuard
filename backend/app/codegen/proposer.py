import json
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple
import uuid

try:
    from backend.app.codegen.context import _resolve_repo_path, retrieve_codegen_context
    from backend.app.codegen.diff_utils import (
        check_diff_safety,
        dry_run_apply_patch,
        normalize_unified_diff,
        parse_unified_diff,
    )
    from backend.app.codegen.models import ChangeRequest, Proposal, RetrievedContext, utc_now_iso
    from backend.app.codegen.store import CodegenStore
    from backend.app.config import get_codegen_max_diff_lines, get_codegen_max_files
    from backend.app.rag.llm import call_llm_with_system, get_llm_config
    from backend.app.rag.safety import redact_secrets
    from backend.app.storage import get_result_store
except ImportError:
    from app.codegen.context import _resolve_repo_path, retrieve_codegen_context
    from app.codegen.diff_utils import (
        check_diff_safety,
        dry_run_apply_patch,
        normalize_unified_diff,
        parse_unified_diff,
    )
    from app.codegen.models import ChangeRequest, Proposal, RetrievedContext, utc_now_iso
    from app.codegen.store import CodegenStore
    from app.config import get_codegen_max_diff_lines, get_codegen_max_files
    from app.rag.llm import call_llm_with_system, get_llm_config
    from app.rag.safety import redact_secrets
    from app.storage import get_result_store

MAX_REPAIR_ATTEMPTS = 2

CODEGEN_SYSTEM_PROMPT = (
    "You are CodeGenGuard's code-change proposal assistant. "
    "Generate ONLY minimal, idiomatic code changes grounded in the provided repository context. "
    "Follow these strict rules:\n"
    "1. Return ONLY a single valid JSON object (no surrounding prose) with keys:\n"
    '   {"explanation": "<short 1-3 sentence summary>", "assumptions": ["..."], "diff": "<valid unified diff>"}\n'
    "2. The `diff` must be a standard unified diff with `--- a/<rel_path>` and `+++ b/<rel_path>` headers "
    "and exact `@@ -start,count +start,count @@` hunk headers matching the provided files.\n"
    "3. Only touch repository source/test files. Never edit `.git`, `.env`, secrets, credentials, or binary files.\n"
    "4. Match the repository's existing naming, docstring, typing, and error-handling conventions."
)


def _format_context_prompt(
    ctx: RetrievedContext,
    max_files: int,
    max_diff_lines: int,
) -> str:
    sections: List[str] = [
        f"Repository: {ctx.repo_id}",
        f"Constraints: max_files={max_files}, max_changed_lines={max_diff_lines}",
        f"Change Request: {ctx.request}",
    ]

    if ctx.relevant_files:
        files_lines = [
            f"- {f['file']} (reason={f.get('reason')}, risk={f.get('risk_category')} {f.get('risk_score')})"
            for f in ctx.relevant_files
        ]
        sections.append("Relevant Files:\n" + "\n".join(files_lines))

    if ctx.dependents:
        dep_lines = [
            f"- {f}: total_impacted={info.get('total_impacted', 0)}, direct={info.get('direct_count', 0)}, imports={info.get('imports', [])[:6]}"
            for f, info in ctx.dependents.items()
        ]
        sections.append("Dependency & Impact Info:\n" + "\n".join(dep_lines))

    if ctx.related_tests:
        sections.append("Related Test Files:\n" + "\n".join(f"- {t}" for t in ctx.related_tests))

    if ctx.style_hints:
        sections.append("Coding Patterns & Style Hints:\n" + json.dumps(ctx.style_hints, indent=2))

    if ctx.quality_summary:
        q_brief = {
            f: {
                "tech_debt_level": q.get("tech_debt_level"),
                "smell_count": q.get("smell_count"),
                "top_smells": [s.get("type") for s in q.get("smells", [])[:3]],
            }
            for f, q in ctx.quality_summary.items()
        }
        sections.append("Quality Indicators:\n" + json.dumps(q_brief, indent=2))

    if ctx.snippets:
        snip_blocks = [
            f"[{i}] file={s.file} lines={s.lines} type={s.type}\n{s.text}"
            for i, s in enumerate(ctx.snippets, start=1)
        ]
        sections.append("Code & Test Snippets:\n" + "\n\n".join(snip_blocks))

    return "\n\n".join(sections)


def _extract_json_or_diff(raw_output: str) -> Tuple[str, str, List[str]]:
    """
    Parse LLM output into (diff_text, explanation, assumptions).
    Supports clean JSON, ```json ... ``` blocks, or raw ```diff ... ``` blocks.
    """
    text = (raw_output or "").strip()
    if not text:
        return "", "", []

    # Try stripping outer markdown code fence for JSON
    json_candidates: List[str] = [text]
    fenced_json = re.findall(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", text, re.IGNORECASE)
    json_candidates = fenced_json + json_candidates

    brace_start = text.find("{")
    brace_end = text.rfind("}")
    if brace_start != -1 and brace_end > brace_start:
        json_candidates.append(text[brace_start : brace_end + 1])

    for cand in json_candidates:
        try:
            obj = json.loads(cand)
            if isinstance(obj, dict) and "diff" in obj:
                diff_val = normalize_unified_diff(str(obj.get("diff") or ""))
                expl = str(obj.get("explanation") or "").strip()
                raw_assump = obj.get("assumptions") or []
                assumptions = (
                    [str(a).strip() for a in raw_assump if str(a).strip()]
                    if isinstance(raw_assump, list)
                    else [str(raw_assump).strip()]
                )
                return diff_val, expl, assumptions
        except Exception:
            continue

    # Fallback: extract fenced diff/patch block or raw unified diff
    diff_blocks = re.findall(r"```(?:diff|patch)?\s*\n([\s\S]*?)```", text, re.IGNORECASE)
    for blk in diff_blocks:
        if "--- " in blk and "+++ " in blk:
            return normalize_unified_diff(blk), "", []

    if "--- " in text and "+++ " in text:
        idx = text.find("diff --git ")
        if idx == -1:
            idx = text.find("--- ")
        return normalize_unified_diff(text[idx:]), "", []

    return "", "", []


def generate_change_proposal(
    repo_id: str,
    data_dir: Path,
    change_request: ChangeRequest,
    max_repairs: int = MAX_REPAIR_ATTEMPTS,
) -> Proposal:
    """
    Retrieve context, invoke configured LLM to produce a unified diff, enforce safety
    checks + `git apply --check` on a temporary copy, and run up to `max_repairs`
    automatic repair attempts on failure. Stores the proposal under `<data_dir>/<repo_id>/codegen/`.
    """
    cfg = get_llm_config()
    if not cfg.get("api_key"):
        raise RuntimeError(
            "LLM_API_KEY is not configured. Set LLM_API_KEY in .env to generate code proposals."
        )

    effective_max_files = min(
        change_request.max_files or get_codegen_max_files(),
        get_codegen_max_files(),
    )
    effective_max_lines = min(
        change_request.max_diff_lines or get_codegen_max_diff_lines(),
        get_codegen_max_diff_lines(),
    )

    ctx = retrieve_codegen_context(repo_id=repo_id, data_dir=data_dir, change_request=change_request)
    status_data = get_result_store(data_dir).get_status(repo_id)
    repo_path = _resolve_repo_path(repo_id, data_dir, status_data)
    if repo_path is None or not repo_path.is_dir():
        raise FileNotFoundError(
            f"Local repository checkout for '{repo_id}' is unavailable; cannot verify patch application."
        )

    base_prompt = _format_context_prompt(ctx, effective_max_files, effective_max_lines)
    attempts: List[Dict[str, Any]] = []

    final_diff = ""
    final_explanation = ""
    final_assumptions: List[str] = []
    final_files: List[str] = []
    final_stats: Dict[str, int] = {"added_lines": 0, "deleted_lines": 0, "changed_lines": 0, "hunks": 0}
    succeeded = False

    user_message = base_prompt
    last_error = ""
    last_raw_diff = ""

    for attempt_idx in range(1, max_repairs + 2):
        if attempt_idx > 1:
            user_message = (
                f"{base_prompt}\n\n"
                f"PREVIOUS ATTEMPT FAILED (attempt {attempt_idx - 1}).\n"
                f"Exact Error:\n{last_error}\n\n"
                f"Previous Diff:\n{last_raw_diff[:4000]}\n\n"
                "Fix the unified diff so it satisfies every safety rule and applies cleanly with `git apply --check`. "
                "Return ONLY the JSON object."
            )

        raw_response: Optional[str] = None
        call_err: Optional[str] = None
        try:
            raw_response = call_llm_with_system(
                system_prompt=CODEGEN_SYSTEM_PROMPT,
                user_message=user_message,
                max_tokens=2200,
                temperature=0.1,
                timeout_sec=60.0,
            )
        except Exception as exc:
            call_err = f"{type(exc).__name__}: {exc}"

        if call_err or not raw_response:
            last_error = call_err or "LLM returned empty response."
            attempts.append(
                {
                    "attempt": attempt_idx,
                    "status": "error",
                    "error": last_error,
                    "timestamp": utc_now_iso(),
                }
            )
            continue

        diff_text, explanation, assumptions = _extract_json_or_diff(raw_response)
        last_raw_diff = diff_text or raw_response[:1000]
        parsed = parse_unified_diff(diff_text)
        safety_violations = check_diff_safety(
            parsed,
            max_files=effective_max_files,
            max_diff_lines=effective_max_lines,
        )

        if safety_violations:
            last_error = "; ".join(safety_violations)
            final_diff = parsed.get("normalized_diff") or diff_text
            final_explanation = explanation
            final_assumptions = assumptions
            final_files = parsed.get("files", [])
            final_stats = {
                "added_lines": int(parsed.get("added_lines", 0)),
                "deleted_lines": int(parsed.get("deleted_lines", 0)),
                "changed_lines": int(parsed.get("changed_lines", 0)),
                "hunks": int(parsed.get("hunks", 0)),
            }
            attempts.append(
                {
                    "attempt": attempt_idx,
                    "status": "safety_or_parse_failed",
                    "error": last_error,
                    "files": final_files,
                    "timestamp": utc_now_iso(),
                }
            )
            continue

        apply_ok, apply_msg, _ = dry_run_apply_patch(repo_path, parsed["normalized_diff"], apply_changes=False)
        if not apply_ok:
            last_error = f"git apply --check failed: {apply_msg}"
            final_diff = parsed["normalized_diff"]
            final_explanation = explanation
            final_assumptions = assumptions
            final_files = parsed["files"]
            final_stats = {
                "added_lines": int(parsed["added_lines"]),
                "deleted_lines": int(parsed["deleted_lines"]),
                "changed_lines": int(parsed["changed_lines"]),
                "hunks": int(parsed["hunks"]),
            }
            attempts.append(
                {
                    "attempt": attempt_idx,
                    "status": "apply_check_failed",
                    "error": last_error,
                    "files": final_files,
                    "timestamp": utc_now_iso(),
                }
            )
            continue

        # Passed parse, safety rules, and git apply --check
        succeeded = True
        final_diff = parsed["normalized_diff"]
        final_explanation = explanation or "Proposed unified diff generated from repository context."
        final_assumptions = assumptions
        final_files = parsed["files"]
        final_stats = {
            "added_lines": int(parsed["added_lines"]),
            "deleted_lines": int(parsed["deleted_lines"]),
            "changed_lines": int(parsed["changed_lines"]),
            "hunks": int(parsed["hunks"]),
        }
        attempts.append(
            {
                "attempt": attempt_idx,
                "status": "passed",
                "error": None,
                "files": final_files,
                "timestamp": utc_now_iso(),
            }
        )
        break

    now_iso = utc_now_iso()
    proposal_id = f"prop_{uuid.uuid4().hex[:12]}"
    proposal = Proposal(
        proposal_id=proposal_id,
        repo_id=repo_id,
        request=redact_secrets(change_request.request),
        target_files=change_request.target_files,
        diff=final_diff,
        explanation=(
            final_explanation
            if succeeded
            else f"Generation failed: {last_error}"
            + (f" (LLM note: {final_explanation})" if final_explanation else "")
        ),
        assumptions=final_assumptions,
        changed_files=final_files,
        diff_stats=final_stats,
        context_sources=ctx.sources,
        attempts=attempts,
        model_used=cfg.get("model"),
        provider_used=cfg.get("provider"),
        status="proposed" if succeeded else "invalid",
        revision=1,
        revisions=[
            {
                "revision": 1,
                "diff": final_diff,
                "changed_files": final_files,
                "source": "llm",
                "timestamp": now_iso,
            }
        ],
        created_at=now_iso,
        updated_at=now_iso,
    )

    store = CodegenStore(data_dir)
    return store.save_proposal(proposal)
