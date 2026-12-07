import pytest
from fastapi.testclient import TestClient
from backend.app.main import app, DATA_DIR


@pytest.fixture
def client():
    return TestClient(app)


def test_health_check(client):
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["service"] == "CodeGenGuard"


def test_list_repos(client):
    response = client.get("/repos")
    assert response.status_code == 200
    assert isinstance(response.json(), list)


def test_analyze_empty_request(client):
    response = client.post("/analyze", json={"repo": "   "})
    assert response.status_code == 400
    assert "cannot be empty" in response.json()["detail"]


def test_get_nonexistent_repo_status(client):
    response = client.get("/repos/non_existent_12345/status")
    assert response.status_code == 404


def test_get_repo_files_and_graph_existing(client):
    # pallets_click was analyzed earlier in test_run
    click_dir = DATA_DIR / "pallets_click"
    if (click_dir / "risk.json").exists():
        res_files = client.get("/repos/pallets_click/files")
        assert res_files.status_code == 200
        files_data = res_files.json()
        assert len(files_data) > 0
        assert "risk_score" in files_data[0]
        assert "risk_factors" in files_data[0]

        res_graph = client.get("/repos/pallets_click/graph")
        assert res_graph.status_code == 200
        graph_data = res_graph.json()
        assert "nodes" in graph_data

        res_impact = client.get("/repos/pallets_click/impact?file=src/click/core.py&depth=2")
        assert res_impact.status_code == 200
        impact_data = res_impact.json()
        assert impact_data["found_in_graph"] is True
        assert impact_data["total_impacted"] > 0

        res_overview = client.get("/repos/pallets_click/overview")
        assert res_overview.status_code == 200
        ov_data = res_overview.json()
        assert ov_data["language"] == "Python"
        assert ov_data["file_count"] > 0
        assert ov_data["total_loc"] > 0
        assert len(ov_data["complexity_distribution"]) == 4
        assert len(ov_data["commits_over_time"]) > 0
