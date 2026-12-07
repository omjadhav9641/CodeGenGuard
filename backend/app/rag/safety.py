import re
from typing import Any, Dict, List

DEFAULT_MAX_CHUNK_CHARS = 1600
DEFAULT_MAX_TOTAL_CHARS = 10000

# Patterns for common API keys, tokens, private keys, and secret assignments
_SECRET_PATTERNS = [
    re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----"),
    re.compile(r"\b(sk-[A-Za-z0-9_-]{16,})\b"),
    re.compile(r"\b(AIza[0-9A-Za-z\-_]{20,})\b"),
    re.compile(r"\b(ghp_[0-9A-Za-z]{20,}|gho_[0-9A-Za-z]{20,}|github_pat_[0-9A-Za-z_]{20,})\b"),
    re.compile(r"\b(gsk_[0-9A-Za-z]{20,})\b"),
    re.compile(r"\b(AKIA[0-9A-Z]{16})\b"),
    re.compile(r"\b(xox[baprs]-[0-9A-Za-z-]{12,})\b"),
    re.compile(r"(Bearer\s+)[A-Za-z0-9._\-+/=]{16,}", re.IGNORECASE),
    re.compile(
        r"(?i)((?:api[_-]?key|secret[_-]?key|access[_-]?token|auth[_-]?token|private[_-]?key|password|passwd|client_secret)\s*[:=]\s*['\"])([^'\"]{8,})(['\"])"
    ),
]


def redact_secrets(text: str) -> str:
    """Redact API keys, tokens, passwords, and private key blocks before LLM calls."""
    if not text:
        return text
    cleaned = text
    for pat in _SECRET_PATTERNS:
        if pat.groups >= 3:
            cleaned = pat.sub(r"\1[REDACTED_SECRET]\3", cleaned)
        elif pat.groups == 1 and "Bearer" in pat.pattern:
            cleaned = pat.sub(r"\1[REDACTED_SECRET]", cleaned)
        else:
            cleaned = pat.sub("[REDACTED_SECRET]", cleaned)
    return cleaned


def truncate_text(text: str, max_chars: int = DEFAULT_MAX_CHUNK_CHARS) -> str:
    """Truncate text cleanly to max_chars."""
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 18].rstrip() + "\n... [truncated]"


def prepare_evidence_for_llm(
    evidence_items: List[Dict[str, Any]],
    max_chunk_chars: int = DEFAULT_MAX_CHUNK_CHARS,
    max_total_chars: int = DEFAULT_MAX_TOTAL_CHARS,
) -> List[Dict[str, Any]]:
    """Redact secrets and enforce per-chunk + total character budgets on evidence."""
    prepared: List[Dict[str, Any]] = []
    remaining = max_total_chars

    for item in evidence_items:
        if remaining <= 100:
            break
        raw_text = str(item.get("text", ""))
        redacted = redact_secrets(raw_text)
        allowed = min(max_chunk_chars, remaining)
        bounded = truncate_text(redacted, max_chars=allowed)
        remaining -= len(bounded)

        copy_item = dict(item)
        copy_item["text"] = bounded
        prepared.append(copy_item)

    return prepared
