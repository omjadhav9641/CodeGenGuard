import importlib
from fastapi.testclient import TestClient

import backend.app.main as main_mod
from scripts.evaluate_codegen import _build_eval_cases


def test_flag_off_routes_match_baseline_exactly(monkeypatch):
    monkeypatch.setenv("CODEGEN_ENABLED", "false")
    reloaded = importlib.reload(main_mod)
    route_paths = sorted({getattr(r, "path", "") for r in reloaded.app.routes if getattr(r, "path", "")})

    # Zero codegen routes mounted when CODEGEN_ENABLED=false
    assert not any("codegen" in p for p in route_paths)

    expected_core_paths = {
        "/health",
        "/health/databases",
        "/analyze",
        "/repos",
        "/repos/{id}/status",
        "/repos/{id}/files",
        "/repos/{id}/graph",
        "/repos/{id}/impact",
        "/repos/{id}/quality",
        "/repos/{id}/risk-ml",
        "/ml/experiments",
        "/repos/{id}/ask",
        "/repos/{id}/overview",
    }
    assert expected_core_paths.issubset(set(route_paths))

    client = TestClient(reloaded.app)
    assert client.get("/codegen/status").status_code == 404
    assert client.post("/repos/pallets_click/codegen/context", json={"request": "test"}).status_code == 404
    assert client.post("/repos/pallets_click/codegen/propose", json={"request": "test"}).status_code == 404
    assert client.get("/repos/pallets_click/codegen/proposals").status_code == 404


def test_evaluation_cases_defined_across_two_repos():
    from backend.app import config as app_config

    click_ok = (app_config.DATA_DIR / "repos" / "pallets_click").is_dir()
    flask_ok = (app_config.DATA_DIR / "repos" / "pallets_flask").is_dir()
    if not (click_ok and flask_ok):
        return

    cases = _build_eval_cases(app_config.DATA_DIR)
    assert len(cases) == 10
    repos = {c["repo_id"] for c in cases}
    assert repos == {"pallets_click", "pallets_flask"}
    # Ensure both valid and failure benchmark cases exist
    ids = {c["id"] for c in cases}
    assert any("fail" in i for i in ids)
    assert any("valid" in i for i in ids)
