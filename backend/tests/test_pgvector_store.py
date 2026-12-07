import numpy as np
from fastapi.testclient import TestClient

import backend.app.rag.vectorstore as vs_mod
from backend.app.main import app
from backend.app.rag.pipeline import answer_repo_question
from backend.app.storage import PgvectorVectorStore, get_vector_store


def _make_fake_384_embedder():
    class Fake384Embedder:
        def encode(self, texts, **kwargs):
            vecs = []
            for t in texts:
                tl = t.lower()
                v = np.zeros(384, dtype=np.float32)
                v[0] = 1.0 if ("auth" in tl or "token" in tl or "login" in tl) else 0.0
                v[1] = 1.0 if ("database" in tl or "postgres" in tl or "sql" in tl) else 0.0
                v[2] = 1.0 if ("click" in tl or "command" in tl or "option" in tl) else 0.0
                v[3] = 0.05
                v /= np.linalg.norm(v)
                vecs.append(v)
            return np.vstack(vecs)

    return Fake384Embedder()


def test_pgvector_factory_and_crud_isolation(monkeypatch):
    monkeypatch.setenv("VECTOR_STORE", "pgvector")
    monkeypatch.setattr(vs_mod, "get_embedder", _make_fake_384_embedder)

    store = get_vector_store()
    assert isinstance(store, PgvectorVectorStore)

    repo_a = "__pytest_pgv_repo_a__"
    repo_b = "__pytest_pgv_repo_b__"
    store.delete_by_repo(repo_a)
    store.delete_by_repo(repo_b)

    try:
        assert store.has_index(repo_a) is False
        manifest = store.add_chunks(
            repo_a,
            [
                {
                    "file": "auth.py",
                    "lines": "1-10",
                    "type": "code_function",
                    "symbol": "verify_token",
                    "text": "def verify_token(): check auth token",
                },
                {
                    "file": "db.py",
                    "lines": "1-8",
                    "type": "code_function",
                    "symbol": "connect_pg",
                    "text": "def connect_pg(): postgres database sql",
                },
            ],
        )
        assert manifest["backend"] == "pgvector"
        assert manifest["num_chunks"] == 2
        assert store.has_index(repo_a) is True
        assert store.has_index(repo_b) is False

        store.add_chunks(
            repo_b,
            [
                {
                    "file": "other.py",
                    "lines": "1-5",
                    "type": "code_module",
                    "symbol": "other",
                    "text": "auth login module in repo b",
                }
            ],
        )

        hits_a = store.similarity_search(repo_a, "Where is auth token validated?", top_k=2)
        assert len(hits_a) == 2
        assert hits_a[0]["file"] == "auth.py"
        assert all(h["file"] != "other.py" for h in hits_a)
        assert hits_a[0]["score"] > hits_a[1]["score"]

        store.delete_by_repo(repo_a)
        assert store.has_index(repo_a) is False
        assert store.has_index(repo_b) is True
    finally:
        store.delete_by_repo(repo_a)
        store.delete_by_repo(repo_b)


def test_rag_pipeline_semantic_search_with_pgvector(tmp_path, monkeypatch):
    monkeypatch.setenv("VECTOR_STORE", "pgvector")
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.setattr(vs_mod, "get_embedder", _make_fake_384_embedder)

    repo_id = "__pytest_pgv_rag_demo__"
    repo_src = tmp_path / "repos" / repo_id
    repo_src.mkdir(parents=True)
    (repo_src / "cli_cmd.py").write_text(
        "def command_runner():\n    # handle click command option\n    return True\n",
        encoding="utf-8",
    )
    (repo_src / "storage_sql.py").write_text(
        "def sql_query():\n    # run postgres sql database query\n    return []\n",
        encoding="utf-8",
    )

    store = PgvectorVectorStore()
    store.delete_by_repo(repo_id)
    try:
        res = answer_repo_question(
            repo_id=repo_id,
            repo_path=repo_src,
            data_dir=tmp_path,
            question="How does the CLI handle command options?",
        )
        assert res["question_type"] == "code_search"
        assert res["retrieval_mode"] == "vector_search"
        assert store.has_index(repo_id) is True
        assert res["sources"][0]["file"] == "cli_cmd.py"
    finally:
        store.delete_by_repo(repo_id)
