import os
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
import httpx

STRICT_SYSTEM_PROMPT = (
    "You are CodeGenGuard's repository analysis assistant. "
    "Answer ONLY using the provided evidence blocks below. "
    "Always cite exact file paths and line numbers when referencing code or docs "
    "(e.g., `src/app.py:10-42`). "
    "Never invent file paths, line numbers, metrics, symbols, or behavior that are not "
    "explicitly present in the provided evidence. "
    "If the provided evidence does not contain enough information to answer the question, "
    'respond clearly with: "Not enough evidence in the provided repository data to answer this question."'
)

DEFAULT_MODELS = {
    "gemini": "gemini-2.5-flash",
    "groq": "llama-3.3-70b-versatile",
    "openai": "gpt-4o-mini",
}


def _load_env() -> None:
    project_root = Path(__file__).resolve().parent.parent.parent.parent
    env_path = project_root / ".env"
    if env_path.is_file():
        load_dotenv(env_path, override=False)


def get_llm_config() -> dict:
    _load_env()
    provider = (os.environ.get("LLM_PROVIDER") or "gemini").strip().lower()
    api_key = (os.environ.get("LLM_API_KEY") or "").strip()
    model = (os.environ.get("LLM_MODEL") or DEFAULT_MODELS.get(provider, "gemini-2.5-flash")).strip()
    base_url = (os.environ.get("LLM_BASE_URL") or "").strip()
    return {
        "provider": provider,
        "api_key": api_key,
        "model": model,
        "base_url": base_url,
    }


def call_llm_with_system(
    system_prompt: str,
    user_message: str,
    max_tokens: int = 900,
    temperature: float = 0.1,
    timeout_sec: float = 45.0,
) -> Optional[str]:
    """
    Call the configured LLM provider (gemini, groq, or openai) with a custom
    system prompt and user message. Returns None if LLM_API_KEY is not configured.
    """
    cfg = get_llm_config()
    api_key = cfg["api_key"]
    if not api_key:
        return None

    provider = cfg["provider"]
    model = cfg["model"]
    base_url = cfg["base_url"]

    with httpx.Client(timeout=timeout_sec) as client:
        if provider == "gemini":
            endpoint = (
                base_url
                or f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            )
            resp = client.post(
                endpoint,
                params={"key": api_key},
                json={
                    "systemInstruction": {"parts": [{"text": system_prompt}]},
                    "contents": [{"role": "user", "parts": [{"text": user_message}]}],
                    "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens},
                },
            )
            resp.raise_for_status()
            data = resp.json()
            candidates = data.get("candidates") or []
            if not candidates:
                return None
            parts = candidates[0].get("content", {}).get("parts", [])
            return "".join(p.get("text", "") for p in parts).strip() or None

        if provider in ("groq", "openai"):
            default_url = (
                "https://api.groq.com/openai/v1/chat/completions"
                if provider == "groq"
                else "https://api.openai.com/v1/chat/completions"
            )
            endpoint = base_url or default_url
            resp = client.post(
                endpoint,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "temperature": temperature,
                    "max_tokens": max_tokens,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_message},
                    ],
                },
            )
            resp.raise_for_status()
            data = resp.json()
            choices = data.get("choices") or []
            if not choices:
                return None
            return (choices[0].get("message", {}).get("content") or "").strip() or None

        raise ValueError(f"Unsupported LLM_PROVIDER '{provider}'. Expected gemini, groq, or openai.")


def call_configured_llm(question: str, evidence_prompt: str) -> Optional[str]:
    """
    Call the configured LLM provider (gemini, groq, or openai) using env vars.
    Returns None if LLM_API_KEY is not configured.
    """
    user_message = (
        f"Question: {question}\n\n"
        f"Evidence:\n{evidence_prompt}\n\n"
        "Answer strictly from the evidence above and cite file paths and line numbers."
    )
    return call_llm_with_system(
        system_prompt=STRICT_SYSTEM_PROMPT,
        user_message=user_message,
        max_tokens=900,
        temperature=0.1,
        timeout_sec=45.0,
    )
