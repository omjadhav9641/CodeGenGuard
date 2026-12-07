from fastapi.testclient import TestClient

from backend.app.main import DATA_DIR, app
from backend.app.storage import Neo4jGraphStore, NetworkxGraphStore, get_graph_store
from backend.app.storage.migrate import migrate_json_graphs_to_neo4j


def test_neo4j_factory_and_graph_operations(monkeypatch):
    monkeypatch.setenv("GRAPH_STORE", "neo4j")
    store = get_graph_store()
    assert isinstance(store, Neo4jGraphStore)

    repo_id = "__pytest_neo4j_demo__"
    store.delete_repo_graph(repo_id)
    try:
        graph_data = {
            "directed": True,
            "multigraph": False,
            "graph": {},
            "nodes": [
                {"id": "api.py", "in_degree": 0, "out_degree": 1, "pagerank": 0.1},
                {"id": "service.py", "in_degree": 1, "out_degree": 1, "pagerank": 0.25},
                {"id": "core.py", "in_degree": 2, "out_degree": 0, "pagerank": 0.55},
                {"id": "helper.py", "in_degree": 0, "out_degree": 1, "pagerank": 0.1},
            ],
            "links": [
                {"source": "api.py", "target": "service.py"},
                {"source": "service.py", "target": "core.py"},
                {"source": "helper.py", "target": "core.py"},
            ],
            "circular_dependencies": [["api.py", "service.py"]],
        }
        store.save_graph(repo_id, graph_data)

        loaded = store.get_graph(repo_id)
        assert loaded is not None
        assert len(loaded["nodes"]) == 4
        assert len(loaded["links"]) == 3

        assert store.get_direct_dependents(repo_id, "core.py") == ["helper.py", "service.py"]

        impact = store.get_transitive_dependents(repo_id, "core.py", max_depth=3)
        assert impact["found_in_graph"] is True
        assert impact["direct_count"] == 2
        assert impact["indirect_count"] == 1
        assert impact["total_impacted"] == 3
        assert impact["indirect"][0]["file"] == "api.py"
        assert impact["indirect"][0]["path"] == ["api.py", "service.py", "core.py"]

        assert store.get_shortest_path(repo_id, "api.py", "core.py") == [
            "api.py",
            "service.py",
            "core.py",
        ]
        assert store.get_shortest_path(repo_id, "core.py", "api.py") is None
        assert store.get_circular_dependencies(repo_id) == [["api.py", "service.py"]]

        top = store.get_top_connected_files(repo_id, limit=2)
        assert [n["id"] for n in top] == ["core.py", "service.py"]
    finally:
        store.delete_repo_graph(repo_id)
        store.close()


def test_neo4j_impact_parity_with_networkx_on_pallets_click(monkeypatch):
    if not (DATA_DIR / "pallets_click" / "graph.json").is_file():
        return

    migrate_json_graphs_to_neo4j(data_dir=DATA_DIR)

    nx_store = NetworkxGraphStore(DATA_DIR)
    neo_store = Neo4jGraphStore()
    try:
        nx_imp = nx_store.get_transitive_dependents("pallets_click", "src/click/core.py", max_depth=3)
        neo_imp = neo_store.get_transitive_dependents("pallets_click", "src/click/core.py", max_depth=3)

        assert neo_imp["found_in_graph"] == nx_imp["found_in_graph"]
        assert neo_imp["direct_count"] == nx_imp["direct_count"]
        assert neo_imp["indirect_count"] == nx_imp["indirect_count"]
        assert neo_imp["total_impacted"] == nx_imp["total_impacted"]
        assert {d["file"] for d in neo_imp["direct"]} == {d["file"] for d in nx_imp["direct"]}
        assert {d["file"] for d in neo_imp["indirect"]} == {d["file"] for d in nx_imp["indirect"]}
    finally:
        neo_store.close()


def test_fastapi_graph_and_impact_endpoints_with_neo4j(monkeypatch):
    if not (DATA_DIR / "pallets_click" / "graph.json").is_file():
        return

    client = TestClient(app)
    monkeypatch.setenv("GRAPH_STORE", "networkx")
    nx_graph = client.get("/repos/pallets_click/graph").json()
    nx_imp = client.get(
        "/repos/pallets_click/impact",
        params={"file": "src/click/core.py", "depth": 3},
    ).json()

    monkeypatch.setenv("GRAPH_STORE", "neo4j")
    neo_graph = client.get("/repos/pallets_click/graph").json()
    neo_imp = client.get(
        "/repos/pallets_click/impact",
        params={"file": "src/click/core.py", "depth": 3},
    ).json()
    neo_ask = client.post(
        "/repos/pallets_click/ask",
        json={"question": "What depends on src/click/core.py?"},
    )

    assert len(neo_graph["nodes"]) == len(nx_graph["nodes"])
    assert len(neo_graph["links"]) == len(nx_graph["links"])
    assert neo_graph["circular_dependencies"] == nx_graph["circular_dependencies"]
    assert neo_imp["total_impacted"] == nx_imp["total_impacted"]
    assert neo_imp["direct_count"] == nx_imp["direct_count"]
    assert neo_imp["indirect_count"] == nx_imp["indirect_count"]
    assert neo_ask.status_code == 200
    assert neo_ask.json()["question_type"] == "impact"
