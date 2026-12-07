from pathlib import Path
from typing import Optional

try:
    from backend.app.config import (
        DATA_DIR,
        get_graph_store_backend,
        get_result_store_backend,
        get_vector_store_backend,
    )
    from backend.app.storage.faiss_store import FaissVectorStore
    from backend.app.storage.interfaces import GraphStore, ResultStore, VectorStore
    from backend.app.storage.json_store import JsonResultStore
    from backend.app.storage.neo4j_store import Neo4jGraphStore
    from backend.app.storage.networkx_store import NetworkxGraphStore
    from backend.app.storage.pgvector_store import PgvectorVectorStore
    from backend.app.storage.postgres_store import PostgresResultStore
except ImportError:
    from app.config import (
        DATA_DIR,
        get_graph_store_backend,
        get_result_store_backend,
        get_vector_store_backend,
    )
    from app.storage.faiss_store import FaissVectorStore
    from app.storage.interfaces import GraphStore, ResultStore, VectorStore
    from app.storage.json_store import JsonResultStore
    from app.storage.neo4j_store import Neo4jGraphStore
    from app.storage.networkx_store import NetworkxGraphStore
    from app.storage.pgvector_store import PgvectorVectorStore
    from app.storage.postgres_store import PostgresResultStore


def get_result_store(data_dir: Optional[Path] = None, backend: Optional[str] = None) -> ResultStore:
    target_dir = Path(data_dir) if data_dir is not None else DATA_DIR
    selected = (backend or get_result_store_backend()).strip().lower()
    if selected == "json":
        return JsonResultStore(target_dir)
    if selected == "postgres":
        return PostgresResultStore()
    raise ValueError(
        f"Unsupported RESULT_STORE='{selected}'. Valid options: json, postgres."
    )


def get_graph_store(data_dir: Optional[Path] = None, backend: Optional[str] = None) -> GraphStore:
    target_dir = Path(data_dir) if data_dir is not None else DATA_DIR
    selected = (backend or get_graph_store_backend()).strip().lower()
    if selected == "networkx":
        return NetworkxGraphStore(target_dir)
    if selected == "neo4j":
        return Neo4jGraphStore()
    raise ValueError(
        f"Unsupported GRAPH_STORE='{selected}'. Valid options: networkx, neo4j."
    )


def get_vector_store(data_dir: Optional[Path] = None, backend: Optional[str] = None) -> VectorStore:
    target_dir = Path(data_dir) if data_dir is not None else DATA_DIR
    selected = (backend or get_vector_store_backend()).strip().lower()
    if selected == "faiss":
        return FaissVectorStore(target_dir)
    if selected == "pgvector":
        return PgvectorVectorStore()
    raise ValueError(
        f"Unsupported VECTOR_STORE='{selected}'. Valid options: faiss, pgvector."
    )


__all__ = [
    "ResultStore",
    "GraphStore",
    "VectorStore",
    "JsonResultStore",
    "PostgresResultStore",
    "NetworkxGraphStore",
    "Neo4jGraphStore",
    "FaissVectorStore",
    "PgvectorVectorStore",
    "get_result_store",
    "get_graph_store",
    "get_vector_store",
]
