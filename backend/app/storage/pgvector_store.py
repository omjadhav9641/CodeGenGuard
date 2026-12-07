from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import numpy as np
import psycopg
from pgvector.psycopg import register_vector
from psycopg.rows import dict_row

try:
    from backend.app.config import get_postgres_dsn
    from backend.app.storage.interfaces import VectorStore
except ImportError:
    from app.config import get_postgres_dsn
    from app.storage.interfaces import VectorStore


def _get_vectorstore_mod():
    try:
        import backend.app.rag.vectorstore as vs_mod
        return vs_mod
    except ImportError:
        import app.rag.vectorstore as vs_mod
        return vs_mod


PGVECTOR_SCHEMA_SQL = """
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS code_chunks (
    id BIGSERIAL PRIMARY KEY,
    repo_id TEXT NOT NULL,
    file_path TEXT NOT NULL,
    lines TEXT NOT NULL DEFAULT '1-1',
    chunk_type TEXT NOT NULL DEFAULT 'code_module',
    symbol TEXT,
    content TEXT NOT NULL,
    embedding vector({dim}) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_code_chunks_repo
    ON code_chunks (repo_id);

CREATE INDEX IF NOT EXISTS idx_code_chunks_embedding_hnsw
    ON code_chunks USING hnsw (embedding vector_cosine_ops);
"""


class PgvectorVectorStore(VectorStore):
    """PostgreSQL + pgvector implementation of VectorStore."""

    def __init__(
        self,
        dsn: Optional[str] = None,
        embedding_dim: int = 384,
        auto_init_schema: bool = True,
    ):
        self.dsn = dsn or get_postgres_dsn()
        self.embedding_dim = int(embedding_dim)
        if auto_init_schema:
            self.ensure_schema()

    def ensure_schema(self) -> None:
        with psycopg.connect(self.dsn) as conn:
            with conn.cursor() as cur:
                cur.execute(PGVECTOR_SCHEMA_SQL.format(dim=self.embedding_dim))
            conn.commit()

    def _connect(self) -> psycopg.Connection:
        conn = psycopg.connect(self.dsn, row_factory=dict_row)
        register_vector(conn)
        return conn

    def has_index(self, repo_id: str) -> bool:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT EXISTS(SELECT 1 FROM code_chunks WHERE repo_id = %s) AS exists_flag",
                    (repo_id,),
                )
                row = cur.fetchone()
                return bool(row and row["exists_flag"])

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
        if emb_arr.ndim != 2 or emb_arr.shape[1] != self.embedding_dim:
            raise ValueError(
                f"Expected embedding dimension {self.embedding_dim}, got shape {emb_arr.shape}."
            )

        rows = [
            (
                repo_id,
                str(chunk.get("file", "")),
                str(chunk.get("lines", "1-1")),
                str(chunk.get("type", "code_module")),
                chunk.get("symbol"),
                str(chunk["text"]),
                emb_arr[idx],
            )
            for idx, chunk in enumerate(chunks)
        ]

        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM code_chunks WHERE repo_id = %s", (repo_id,))
                cur.executemany(
                    """
                    INSERT INTO code_chunks (
                        repo_id, file_path, lines, chunk_type, symbol, content, embedding
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    rows,
                )
            conn.commit()

        return {
            "repo_id": repo_id,
            "backend": "pgvector",
            "embedding_model": vs_mod.EMBEDDING_MODEL_NAME,
            "dimension": int(self.embedding_dim),
            "num_chunks": len(chunks),
            "chunk_type_counts": dict(Counter(c["type"] for c in chunks)),
            "built_at": datetime.now(timezone.utc).isoformat(),
        }

    def similarity_search(
        self,
        repo_id: str,
        query: str,
        top_k: int = 6,
    ) -> List[Dict[str, Any]]:
        vs_mod = _get_vectorstore_mod()
        embedder = vs_mod.get_embedder()
        q_emb = embedder.encode([query], show_progress_bar=False, normalize_embeddings=True)
        q_vec = np.asarray(q_emb, dtype=np.float32)[0]
        if q_vec.shape[0] != self.embedding_dim:
            raise ValueError(
                f"Expected query embedding dimension {self.embedding_dim}, got {q_vec.shape[0]}."
            )

        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        file_path,
                        lines,
                        chunk_type,
                        symbol,
                        content,
                        1.0 - (embedding <=> %s) AS score
                    FROM code_chunks
                    WHERE repo_id = %s
                    ORDER BY embedding <=> %s ASC
                    LIMIT %s
                    """,
                    (q_vec, repo_id, q_vec, int(top_k)),
                )
                rows = cur.fetchall()

        return [
            {
                "file": row["file_path"],
                "lines": row["lines"],
                "type": row["chunk_type"],
                "symbol": row["symbol"],
                "text": row["content"],
                "score": round(float(row["score"]), 4),
            }
            for row in rows
        ]

    def delete_by_repo(self, repo_id: str) -> None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM code_chunks WHERE repo_id = %s", (repo_id,))
            conn.commit()
