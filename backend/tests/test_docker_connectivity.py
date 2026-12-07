import psycopg
from fastapi.testclient import TestClient

from backend.app.config import get_postgres_dsn
from backend.app.main import app
from backend.app.storage.db_health import check_neo4j_connection, check_postgres_connection


def test_postgres_pgvector_connection_and_vector_query():
    res = check_postgres_connection()
    assert res["ok"] is True
    assert res["pgvector_version"]

    # Verify vector(3) column + cosine distance operator inside rolled-back transaction
    with psycopg.connect(get_postgres_dsn(), autocommit=False) as conn:
        with conn.cursor() as cur:
            cur.execute("CREATE TEMP TABLE tmp_vec_probe (id int, emb vector(3)) ON COMMIT DROP")
            cur.execute(
                "INSERT INTO tmp_vec_probe VALUES (1, '[1,0,0]'), (2, '[0,1,0]')"
            )
            cur.execute(
                "SELECT id FROM tmp_vec_probe ORDER BY emb <=> '[0.9,0.1,0]'::vector LIMIT 1"
            )
            nearest_id = cur.fetchone()[0]
            assert nearest_id == 1
        conn.rollback()


def test_neo4j_bolt_connection():
    res = check_neo4j_connection()
    assert res["ok"] is True


def test_databases_health_endpoint():
    client = TestClient(app)
    resp = client.get("/health/databases")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["postgres"]["ok"] is True
    assert payload["neo4j"]["ok"] is True
    assert payload["active_backends"]["result_store"] in ("json", "postgres")
