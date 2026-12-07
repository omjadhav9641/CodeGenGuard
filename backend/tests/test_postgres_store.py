import json
from fastapi.testclient import TestClient

from backend.app.main import DATA_DIR, app
from backend.app.storage import JsonResultStore, PostgresResultStore, get_result_store
from backend.app.storage.migrate import migrate_json_to_postgres


def test_postgres_factory_and_crud_roundtrip(monkeypatch):
    monkeypatch.setenv("RESULT_STORE", "postgres")
    store = get_result_store()
    assert isinstance(store, PostgresResultStore)

    repo_id = "__pytest_pg_crud_demo__"
    store.delete_repo(repo_id)
    try:
        assert store.get_status(repo_id) is None
        assert store.get_metrics(repo_id) is None
        assert store.get_risk_results(repo_id) is None

        st1 = store.save_status(repo_id, "demo/repo", "running", "Step 1")
        st2 = store.save_status(repo_id, "demo/repo", "done", "Finished")
        assert st2["created_at"] == st1["created_at"]
        assert store.get_status(repo_id)["status"] == "done"

        store.save_metrics(
            repo_id,
            [{"file": "a.py", "loc": 50}, {"file": "b.py", "loc": 20}],
        )
        # Re-saving replaces stale rows
        store.save_metrics(repo_id, [{"file": "a.py", "loc": 55}])
        metrics = store.get_metrics(repo_id)
        assert len(metrics) == 1 and metrics[0]["loc"] == 55

        store.save_git_stats(repo_id, [{"file": "a.py", "commit_count": 7, "churn": 80}])
        assert store.get_git_stats(repo_id)[0]["commit_count"] == 7

        store.save_risk_results(
            repo_id,
            [
                {"file": "low.py", "risk_score": 0.15, "risk_category": "Low"},
                {"file": "high.py", "risk_score": 0.91, "risk_category": "High"},
            ],
        )
        risk = store.get_risk_results(repo_id)
        assert [r["file"] for r in risk] == ["high.py", "low.py"]

        store.save_quality_report(
            repo_id,
            {"repo_id": repo_id, "summary": {"total_smells": 3, "total_files": 2}, "files": []},
        )
        assert store.get_quality_report(repo_id)["summary"]["total_smells"] == 3

        store.save_impact_result(repo_id, "high.py", 3, {"target_file": "high.py", "total_impacted": 2})
        assert store.get_impact_result(repo_id, "high.py", 3)["total_impacted"] == 2

        store.save_ml_predictions(repo_id, {"available": True, "files": [{"file": "high.py"}]})
        assert store.get_ml_predictions(repo_id)["available"] is True

        repos = {r["id"]: r for r in store.list_repos()}
        assert repo_id in repos
        assert repos[repo_id]["file_count"] == 2
        assert repos[repo_id]["high_risk_count"] == 1
    finally:
        store.delete_repo(repo_id)


def test_migrate_json_to_postgres_idempotent(tmp_path):
    repo_id = "__pytest_pg_migrate_demo__"
    pg_store = PostgresResultStore()
    pg_store.delete_repo(repo_id)
    try:
        js = JsonResultStore(tmp_path)
        js.save_status(repo_id, "org/mig", "done", "Done")
        js.save_metrics(repo_id, [{"file": "core.py", "loc": 100, "cc_avg": 3.0, "cc_max": 5}])
        js.save_git_stats(repo_id, [{"file": "core.py", "commit_count": 4, "churn": 40}])
        js.save_risk_results(
            repo_id,
            [{"file": "core.py", "loc": 100, "risk_score": 0.72, "risk_category": "High"}],
        )
        js.save_quality_report(
            repo_id,
            {"repo_id": repo_id, "summary": {"total_files": 1, "total_smells": 1}, "files": []},
        )

        # First and second runs should succeed cleanly without duplicating rows
        res1 = migrate_json_to_postgres(data_dir=tmp_path)
        res2 = migrate_json_to_postgres(data_dir=tmp_path)
        assert repo_id in res1["migrated_repos"]
        assert repo_id in res2["migrated_repos"]
        assert len(pg_store.get_risk_results(repo_id)) == 1
    finally:
        pg_store.delete_repo(repo_id)


def test_fastapi_endpoints_match_between_json_and_postgres(monkeypatch):
    if not (DATA_DIR / "pallets_click" / "risk.json").is_file():
        return

    # Ensure pallets_click JSON is present in PostgreSQL
    migrate_json_to_postgres(data_dir=DATA_DIR)

    client = TestClient(app)
    monkeypatch.setenv("RESULT_STORE", "json")
    json_files = client.get("/repos/pallets_click/files").json()
    json_ov = client.get("/repos/pallets_click/overview").json()
    json_ql = client.get("/repos/pallets_click/quality").json()
    json_ex = client.get("/ml/experiments").json()

    monkeypatch.setenv("RESULT_STORE", "postgres")
    pg_files = client.get("/repos/pallets_click/files").json()
    pg_ov = client.get("/repos/pallets_click/overview").json()
    pg_ql = client.get("/repos/pallets_click/quality").json()
    pg_ex = client.get("/ml/experiments").json()
    pg_ask = client.post(
        "/repos/pallets_click/ask",
        json={"question": "Why is src/click/core.py risky?"},
    )

    assert len(pg_files) == len(json_files)
    assert pg_files[0]["file"] == json_files[0]["file"]
    assert pg_files[0]["risk_score"] == json_files[0]["risk_score"]
    assert pg_ov["file_count"] == json_ov["file_count"]
    assert pg_ov["total_loc"] == json_ov["total_loc"]
    assert pg_ov["risk_counts"] == json_ov["risk_counts"]
    assert pg_ql["summary"] == json_ql["summary"]
    assert pg_ex["available"] == json_ex["available"]
    assert pg_ask.status_code == 200
    assert pg_ask.json()["sources"][0]["file"] == "src/click/core.py"
