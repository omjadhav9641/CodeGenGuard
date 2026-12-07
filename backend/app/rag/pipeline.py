from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from backend.app.rag.chunker import build_repo_knowledge_chunks
    from backend.app.rag.classifier import classify_question
    from backend.app.rag.llm import call_configured_llm, get_llm_config
    from backend.app.rag.safety import prepare_evidence_for_llm
    from backend.app.rag.structured import retrieve_structured_evidence
    from backend.app.rag.vectorstore import build_or_load_vector_store, search_vector_store
    from backend.app.storage import get_vector_store
except ImportError:
    from app.rag.chunker import build_repo_knowledge_chunks
    from app.rag.classifier import classify_question
    from app.rag.llm import call_configured_llm, get_llm_config
    from app.rag.safety import prepare_evidence_for_llm
    from app.rag.structured import retrieve_structured_evidence
    from app.rag.vectorstore import build_or_load_vector_store, search_vector_store
    from app.storage import get_vector_store


def _format_evidence_prompt(evidence_items: List[Dict[str, Any]]) -> str:
    blocks: List[str] = []
    for idx, item in enumerate(evidence_items, start=1):
        blocks.append(
            f"[{idx}] file={item['file']} lines={item['lines']} type={item['type']}\n"
            f"{item['text']}"
        )
    return "\n\n".join(blocks)


def _deterministic_fallback_answer(
    question: str,
    question_type: str,
    evidence_items: List[Dict[str, Any]],
    llm_error: Optional[str] = None,
) -> str:
    if not evidence_items:
        return "Not enough evidence in the analyzed repository data to answer this question."

    lines: List[str] = []
    if question_type == "code_search":
        lines.append(
            "Relevant repository evidence (deterministic summary; configure LLM_API_KEY in .env for synthesized prose):"
        )
    else:
        lines.append(f"Based on the repository's {question_type.replace('_', ' ')} data:")

    for item in evidence_items[:5]:
        cite = f"{item['file']}:{item['lines']}"
        snippet = item["text"].splitlines()
        preview = " ".join(snippet[:3])[:260]
        lines.append(f"- `{cite}` ({item['type']}): {preview}")

    if llm_error:
        lines.append(f"\n(Note: LLM synthesis fell back to evidence summary: {llm_error})")
    return "\n".join(lines)


def answer_repo_question(
    repo_id: str,
    repo_path: Optional[Path],
    data_dir: Path,
    question: str,
    top_k: int = 6,
) -> Dict[str, Any]:
    """
    Full Module 6 query pipeline:
      1. Classify question
      2. Answer structured questions from JSON/graph data directly
      3. Answer semantic questions via FAISS top-k vector search
      4. Redact secrets + truncate chunks, then query configured LLM with strict prompt
    """
    question_type = classify_question(question)

    raw_evidence: List[Dict[str, Any]] = []
    retrieval_mode = "structured_json_graph"

    if question_type != "code_search":
        raw_evidence = retrieve_structured_evidence(repo_id, data_dir, question, question_type)

    if not raw_evidence:
        retrieval_mode = "vector_search"
        vector_store = get_vector_store(data_dir)
        if not vector_store.has_index(repo_id):
            if repo_path is None or not Path(repo_path).is_dir():
                raise RuntimeError(
                    f"Cannot build vector index for '{repo_id}': repository source path is unavailable."
                )
            chunks = build_repo_knowledge_chunks(
                repo_id=repo_id,
                repo_path=Path(repo_path),
                data_dir=data_dir,
            )
            vector_store.add_chunks(repo_id, chunks)
        raw_evidence = vector_store.similarity_search(repo_id, question, top_k=top_k)

    prepared = prepare_evidence_for_llm(raw_evidence)
    evidence_prompt = _format_evidence_prompt(prepared)

    cfg = get_llm_config()
    llm_answer: Optional[str] = None
    llm_error: Optional[str] = None
    if prepared:
        try:
            llm_answer = call_configured_llm(question, evidence_prompt)
        except Exception as exc:
            llm_error = f"{type(exc).__name__}: {exc}"

    if llm_answer:
        answer = llm_answer
        llm_used = True
    else:
        answer = _deterministic_fallback_answer(question, question_type, prepared, llm_error=llm_error)
        llm_used = False

    # Deduplicate sources while preserving order
    seen_sources = set()
    sources: List[Dict[str, str]] = []
    for item in prepared:
        key = (item["file"], item["lines"], item["type"])
        if key not in seen_sources:
            seen_sources.add(key)
            sources.append(
                {
                    "file": item["file"],
                    "lines": item["lines"],
                    "type": item["type"],
                }
            )

    return {
        "answer": answer,
        "sources": sources,
        "evidence_used": prepared,
        "question_type": question_type,
        "retrieval_mode": retrieval_mode,
        "llm_used": llm_used,
        "llm_provider": cfg["provider"] if llm_used else None,
        "llm_error": llm_error,
    }
