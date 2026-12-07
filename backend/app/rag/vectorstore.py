from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

import faiss
import numpy as np
import os

try:
    from backend.app.rag.chunker import build_repo_knowledge_chunks
except ImportError:
    from app.rag.chunker import build_repo_knowledge_chunks

EMBEDDING_MODEL_NAME = "all-MiniLM-L6-v2"
_EMBEDDER_CACHE = None


def get_embedder():
    """Lazy-load SentenceTransformer('all-MiniLM-L6-v2') locally."""
    global _EMBEDDER_CACHE
    if _EMBEDDER_CACHE is None:
        # Avoid Rust xet-core proxy/TLS incompatibilities on Windows and suppress symlink noise
        os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
        os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
        from sentence_transformers import SentenceTransformer

        _EMBEDDER_CACHE = SentenceTransformer(EMBEDDING_MODEL_NAME)
    return _EMBEDDER_CACHE


def build_or_load_vector_store(
    repo_id: str,
    repo_path: Optional[Path],
    data_dir: Path,
    force_rebuild: bool = False,
) -> Dict[str, Any]:
    """
    Build or load a local FAISS vector store in `data/<repo_id>/vectors/`.
    """
    vectors_dir = data_dir / repo_id / "vectors"
    index_path = vectors_dir / "index.faiss"
    chunks_path = vectors_dir / "chunks.json"
    manifest_path = vectors_dir / "manifest.json"

    if not force_rebuild and index_path.is_file() and chunks_path.is_file():
        index = faiss.read_index(str(index_path))
        chunks = json.loads(chunks_path.read_text(encoding="utf-8"))
        manifest = (
            json.loads(manifest_path.read_text(encoding="utf-8"))
            if manifest_path.is_file()
            else {}
        )
        return {"index": index, "chunks": chunks, "manifest": manifest}

    chunks = build_repo_knowledge_chunks(repo_id, repo_path, data_dir)
    if not chunks:
        raise RuntimeError(f"No indexable chunks found for repository '{repo_id}'.")

    embedder = get_embedder()
    texts = [c["text"] for c in chunks]
    embeddings = embedder.encode(
        texts,
        batch_size=64,
        show_progress_bar=False,
        normalize_embeddings=True,
    )
    emb_arr = np.asarray(embeddings, dtype=np.float32)

    dim = emb_arr.shape[1]
    index = faiss.IndexFlatIP(dim)
    index.add(emb_arr)

    vectors_dir.mkdir(parents=True, exist_ok=True)
    faiss.write_index(index, str(index_path))
    chunks_path.write_text(json.dumps(chunks, indent=2), encoding="utf-8")

    type_counts = dict(Counter(c["type"] for c in chunks))
    manifest = {
        "repo_id": repo_id,
        "embedding_model": EMBEDDING_MODEL_NAME,
        "dimension": int(dim),
        "num_chunks": len(chunks),
        "chunk_type_counts": type_counts,
        "built_at": datetime.now(timezone.utc).isoformat(),
    }
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    return {"index": index, "chunks": chunks, "manifest": manifest}


def search_vector_store(
    store: Dict[str, Any],
    query: str,
    top_k: int = 6,
) -> List[Dict[str, Any]]:
    """Run cosine-similarity search against the local FAISS index."""
    index = store["index"]
    chunks = store["chunks"]
    if not chunks or index.ntotal == 0:
        return []

    embedder = get_embedder()
    q_emb = embedder.encode([query], show_progress_bar=False, normalize_embeddings=True)
    q_arr = np.asarray(q_emb, dtype=np.float32)

    k = min(top_k, len(chunks))
    scores, indices = index.search(q_arr, k)

    results: List[Dict[str, Any]] = []
    for score, idx in zip(scores[0], indices[0]):
        if idx < 0 or idx >= len(chunks):
            continue
        item = dict(chunks[idx])
        item["score"] = round(float(score), 4)
        results.append(item)
    return results
