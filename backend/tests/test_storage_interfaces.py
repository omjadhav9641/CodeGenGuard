import numpy as np
import pytest

import backend.app.rag.vectorstore as vs_mod
from backend.app.storage import (
    FaissVectorStore,
    GraphStore,
    JsonResultStore,
    NetworkxGraphStore,
    ResultStore,
    VectorStore,
    get_graph_store,
    get_result_store,
    get_vector_store,
)


def test_factory_defaults_and_env_selection(tmp_path, monkeypatch):
    monkeypatch.delenv("RESULT_STORE", raising=False)
    monkeypatch.delenv("GRAPH_STORE", raising=False)
    monkeypatch.delenv("VECTOR_STORE", raising=False)

    rs = get_result_store(tmp_path)
    gs = get_graph_store(tmp_path)
    vs = get_vector_store(tmp_path)

    assert isinstance(rs, ResultStore) and isinstance(rs, JsonResultStore)
    assert isinstance(gs, GraphStore) and isinstance(gs, NetworkxGraphStore)
    assert isinstance(vs, VectorStore) and isinstance(vs, FaissVectorStore)

    monkeypatch.setenv("RESULT_STORE", "invalid_backend")
    with pytest.raises(ValueError, match="Unsupported RESULT_STORE"):
        get_result_store(tmp_path)

    monkeypatch.setenv("GRAPH_STORE", "invalid_backend")
    with pytest.raises(ValueError, match="Unsupported GRAPH_STORE"):
        get_graph_store(tmp_path)

    monkeypatch.setenv("VECTOR_STORE", "invalid_backend")
    with pytest.raises(ValueError, match="Unsupported VECTOR_STORE"):
        get_vector_store(tmp_path)


def test_json_result_store_crud(tmp_path):
    store = JsonResultStore(tmp_path)
    repo_id = "org_demo"

    st1 = store.save_status(repo_id, "org/demo", "running", "Step 1")
    st2 = store.save_status(repo_id, "org/demo", "done", "Finished")
    assert st2["created_at"] == st1["created_at"]
    assert store.get_status(repo_id)["status"] == "done"

    store.save_metrics(repo_id, [{"file": "a.py", "loc": 42}])
    assert store.get_metrics(repo_id)[0]["loc"] == 42

    store.save_git_stats(repo_id, [{"file": "a.py", "commit_count": 5}])
    assert store.get_git_stats(repo_id)[0]["commit_count"] == 5

    store.save_risk_results(
        repo_id,
        [
            {"file": "a.py", "risk_score": 0.9, "risk_category": "High"},
            {"file": "b.py", "risk_score": 0.2, "risk_category": "Low"},
        ],
    )
    assert len(store.get_risk_results(repo_id)) == 2

    store.save_quality_report(repo_id, {"repo_id": repo_id, "summary": {"total_smells": 1}, "files": []})
    assert store.get_quality_report(repo_id)["summary"]["total_smells"] == 1

    store.save_impact_result(repo_id, "b.py", 3, {"target_file": "b.py", "total_impacted": 1})
    assert store.get_impact_result(repo_id, "b.py", 3)["total_impacted"] == 1

    store.save_ml_experiments({"best_model": "xgboost"})
    assert store.get_ml_experiments()["best_model"] == "xgboost"

    store.save_ml_predictions(repo_id, {"available": True, "files": []})
    assert store.get_ml_predictions(repo_id)["available"] is True

    repos = store.list_repos()
    assert len(repos) == 1
    assert repos[0]["id"] == repo_id
    assert repos[0]["file_count"] == 2
    assert repos[0]["high_risk_count"] == 1


def test_networkx_graph_store_operations(tmp_path):
    store = NetworkxGraphStore(tmp_path)
    repo_id = "graph_demo"
    graph_data = {
        "directed": True,
        "multigraph": False,
        "graph": {},
        "nodes": [
            {"id": "a.py", "in_degree": 0, "out_degree": 1, "pagerank": 0.1},
            {"id": "b.py", "in_degree": 1, "out_degree": 1, "pagerank": 0.3},
            {"id": "c.py", "in_degree": 1, "out_degree": 0, "pagerank": 0.5},
        ],
        "links": [
            {"source": "a.py", "target": "b.py"},
            {"source": "b.py", "target": "c.py"},
        ],
        "circular_dependencies": [["a.py", "b.py"]],
    }
    store.save_graph(repo_id, graph_data)

    loaded = store.get_graph(repo_id)
    assert loaded is not None and len(loaded["nodes"]) == 3
    assert store.get_direct_dependents(repo_id, "c.py") == ["b.py"]

    impact = store.get_transitive_dependents(repo_id, "c.py", max_depth=3)
    assert impact["found_in_graph"] is True
    assert impact["direct_count"] == 1
    assert impact["indirect_count"] == 1
    assert impact["total_impacted"] == 2

    assert store.get_shortest_path(repo_id, "a.py", "c.py") == ["a.py", "b.py", "c.py"]
    assert store.get_shortest_path(repo_id, "c.py", "a.py") is None
    assert store.get_circular_dependencies(repo_id) == [["a.py", "b.py"]]

    top = store.get_top_connected_files(repo_id, limit=2)
    assert [n["id"] for n in top] == ["c.py", "b.py"]


def test_faiss_vector_store_crud_with_mocked_embedder(tmp_path, monkeypatch):
    class FakeEmbedder:
        def encode(self, texts, **kwargs):
            vecs = []
            for t in texts:
                tl = t.lower()
                v = np.array(
                    [
                        1.0 if "database" in tl else 0.0,
                        1.0 if "routing" in tl else 0.0,
                        0.1,
                    ],
                    dtype=np.float32,
                )
                v /= np.linalg.norm(v)
                vecs.append(v)
            return np.vstack(vecs)

    monkeypatch.setattr(vs_mod, "get_embedder", lambda: FakeEmbedder())

    store = FaissVectorStore(tmp_path)
    repo_id = "vec_demo"
    assert store.has_index(repo_id) is False

    chunks = [
        {"file": "db.py", "lines": "1-5", "type": "code_function", "symbol": "connect_db", "text": "database pool"},
        {"file": "routes.py", "lines": "1-5", "type": "code_function", "symbol": "route", "text": "http routing"},
    ]
    manifest = store.add_chunks(repo_id, chunks)
    assert manifest["num_chunks"] == 2
    assert store.has_index(repo_id) is True

    hits = store.similarity_search(repo_id, "database connection", top_k=1)
    assert len(hits) == 1
    assert hits[0]["file"] == "db.py"

    store.delete_by_repo(repo_id)
    assert store.has_index(repo_id) is False
