import pytest


@pytest.fixture(autouse=True)
def _default_fallback_backends_for_unit_tests(monkeypatch):
    """
    Keep unit tests using isolated tmp_path directories deterministic even when
    local .env enables Postgres/Neo4j/pgvector/Tree-sitter for runtime demos.
    Backend-specific test modules override these explicitly with monkeypatch.setenv.
    """
    monkeypatch.setenv("RESULT_STORE", "json")
    monkeypatch.setenv("GRAPH_STORE", "networkx")
    monkeypatch.setenv("VECTOR_STORE", "faiss")
    monkeypatch.setenv("PARSER", "ast")
    monkeypatch.setenv("CODEGEN_ENABLED", "false")
