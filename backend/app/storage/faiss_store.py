from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
from typing import Any, Dict, List

import faiss
import numpy as np

try:
    from backend.app.storage.interfaces import VectorStore
except ImportError:
    from app.storage.interfaces import VectorStore


def _get_vectorstore_mod():
    try:
        import backend.app.rag.vectorstore as vs_mod
        return vs_mod
    except ImportError:
        import app.rag.vectorstore as vs_mod
        return vs_mod


class FaissVectorStore(VectorStore):
    """Local FAISS vector store implementation persisted in data/<repo_id>/vectors/."""

    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)

    def _vectors_dir(self, repo_id: str) -> Path:
        return self.data_dir / repo_id / "vectors"

    def has_index(self, repo_id: str) -> bool:
        vdir = self._vectors_dir(repo_id)
        return (vdir / "index.faiss").is_file() and (vdir / "chunks.json").is_file()

    def add_chunks(self, repo_id: str, chunks: List[Dict[str, Any]]) -> Dict[str, Any]:
        if not chunks:
            raise RuntimeError(f"No indexable chunks provided for repository '{repo_id}'.")

        vs_mod = _get_vectorstore_mod()
        embedder = vs_mod.get_embedder()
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

        vdir = self._vectors_dir(repo_id)
        vdir.mkdir(parents=True, exist_ok=True)
        faiss.write_index(index, str(vdir / "index.faiss"))
        (vdir / "chunks.json").write_text(json.dumps(chunks, indent=2), encoding="utf-8")

        manifest = {
            "repo_id": repo_id,
            "embedding_model": vs_mod.EMBEDDING_MODEL_NAME,
            "dimension": int(dim),
            "num_chunks": len(chunks),
            "chunk_type_counts": dict(Counter(c["type"] for c in chunks)),
            "built_at": datetime.now(timezone.utc).isoformat(),
        }
        (vdir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        return manifest

    def similarity_search(
        self,
        repo_id: str,
        query: str,
        top_k: int = 6,
    ) -> List[Dict[str, Any]]:
        vdir = self._vectors_dir(repo_id)
        index_path = vdir / "index.faiss"
        chunks_path = vdir / "chunks.json"
        if not index_path.is_file() or not chunks_path.is_file():
            return []

        index = faiss.read_index(str(index_path))
        chunks = json.loads(chunks_path.read_text(encoding="utf-8"))
        if not chunks or index.ntotal == 0:
            return []

        vs_mod = _get_vectorstore_mod()
        embedder = vs_mod.get_embedder()
        q_emb = embedder.encode([query], show_progress_bar=False, normalize_embeddings=True)
        q_arr = np.asarray(q_emb, dtype=np.float32)

        k = min(top_k, len(chunks))
        scores, indices = index.search(q_arr, k)
        results: List[Dict[str, Any]] = []
        for score, idx in zip(scores[0], indices[0]):
            if 0 <= idx < len(chunks):
                item = dict(chunks[idx])
                item["score"] = round(float(score), 4)
                results.append(item)
        return results

    def delete_by_repo(self, repo_id: str) -> None:
        vdir = self._vectors_dir(repo_id)
        if vdir.exists():
            shutil.rmtree(vdir, ignore_errors=True)
