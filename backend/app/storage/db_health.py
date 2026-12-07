from typing import Any, Dict

try:
    from backend.app.config import (
        get_graph_store_backend,
        get_neo4j_settings,
        get_parser_backend,
        get_postgres_dsn,
        get_result_store_backend,
        get_vector_store_backend,
    )
except ImportError:
    from app.config import (
        get_graph_store_backend,
        get_neo4j_settings,
        get_parser_backend,
        get_postgres_dsn,
        get_result_store_backend,
        get_vector_store_backend,
    )


def check_postgres_connection(timeout_seconds: int = 5) -> Dict[str, Any]:
    """Verify PostgreSQL connectivity and pgvector extension readiness."""
    import psycopg

    dsn = get_postgres_dsn()
    with psycopg.connect(dsn, connect_timeout=timeout_seconds) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT version()")
            pg_version = cur.fetchone()[0]
            cur.execute("CREATE EXTENSION IF NOT EXISTS vector")
            cur.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
            row = cur.fetchone()
            vector_version = row[0] if row else None
        conn.commit()
    return {
        "ok": bool(vector_version),
        "postgres_version": pg_version,
        "pgvector_version": vector_version,
    }


def check_neo4j_connection(timeout_seconds: int = 5) -> Dict[str, Any]:
    """Verify Neo4j Bolt connectivity and run a lightweight RETURN 1 check."""
    from neo4j import GraphDatabase

    cfg = get_neo4j_settings()
    driver = GraphDatabase.driver(
        cfg["uri"],
        auth=(cfg["user"], cfg["password"]),
        connection_timeout=timeout_seconds,
    )
    try:
        driver.verify_connectivity()
        with driver.session() as session:
            rec = session.run("RETURN 1 AS ok").single()
            ok_val = rec["ok"] if rec else None
        return {
            "ok": ok_val == 1,
            "uri": cfg["uri"],
        }
    finally:
        driver.close()


def get_active_stack_info() -> Dict[str, str]:
    return {
        "result_store": get_result_store_backend(),
        "graph_store": get_graph_store_backend(),
        "vector_store": get_vector_store_backend(),
        "parser": get_parser_backend(),
    }
