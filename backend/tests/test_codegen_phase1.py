import importlib
from fastapi.testclient import TestClient
import pytest

import backend.app.main as main_mod
from backend.app.codegen.models import (
    ChangeRequest,
    CheckResult,
    Proposal,
    RetrievedContext,
    ReviewDecision,
    ValidationReport,
)
from backend.app.codegen.store import CodegenStore
from backend.app.config import (
    get_codegen_check_timeout_sec,
    get_codegen_config,
    get_codegen_enabled,
    get_codegen_max_diff_lines,
    get_codegen_max_files,
    get_codegen_sandbox_mode,
)


def test_codegen_config_defaults_and_validation(monkeypatch):
    monkeypatch.delenv("CODEGEN_ENABLED", raising=False)
    monkeypatch.delenv("CODEGEN_MAX_FILES", raising=False)
    monkeypatch.delenv("CODEGEN_MAX_DIFF_LINES", raising=False)
    monkeypatch.delenv("CODEGEN_SANDBOX", raising=False)
    monkeypatch.delenv("CODEGEN_CHECK_TIMEOUT_SEC", raising=False)

    assert get_codegen_enabled() is False
    assert get_codegen_max_files() == 5
    assert get_codegen_max_diff_lines() == 500
    assert get_codegen_sandbox_mode() == "docker"
    assert get_codegen_check_timeout_sec() == 60
    assert get_codegen_config()["enabled"] is False

    monkeypatch.setenv("CODEGEN_SANDBOX", "invalid_mode")
    with pytest.raises(ValueError, match="Unsupported CODEGEN_SANDBOX"):
        get_codegen_sandbox_mode()


def test_flag_off_keeps_app_unchanged(monkeypatch):
    monkeypatch.setenv("CODEGEN_ENABLED", "false")
    reloaded = importlib.reload(main_mod)
    route_paths = {getattr(r, "path", "") for r in reloaded.app.routes}
    assert "/codegen/status" not in route_paths

    client = TestClient(reloaded.app)
    assert client.get("/health").status_code == 200
    assert client.get("/repos").status_code == 200
    assert client.get("/codegen/status").status_code == 404


def test_flag_on_mounts_codegen_status(monkeypatch):
    try:
        monkeypatch.setenv("CODEGEN_ENABLED", "true")
        monkeypatch.setenv("CODEGEN_SANDBOX", "off")
        reloaded = importlib.reload(main_mod)
        route_paths = {getattr(r, "path", "") for r in reloaded.app.routes}
        assert "/codegen/status" in route_paths

        client = TestClient(reloaded.app)
        resp = client.get("/codegen/status")
        assert resp.status_code == 200
        data = resp.json()
        assert data["enabled"] is True
        assert data["config"]["max_files"] == 5
        assert data["config"]["max_diff_lines"] == 500
        assert set(data["validators"].keys()) >= {
            "git",
            "ruff",
            "eslint",
            "mypy",
            "pyright",
            "tsc",
            "pytest",
            "docker",
        }
        assert data["validators"]["git"]["available"] is True
        assert data["sandbox"]["available"] is False
        assert data["sandbox"]["mode"] == "off"
    finally:
        monkeypatch.setenv("CODEGEN_ENABLED", "false")
        importlib.reload(main_mod)


def test_codegen_models_and_isolated_store(tmp_path):
    store = CodegenStore(tmp_path)
    req = ChangeRequest(request="Add input validation helper", target_files=["src/click/core.py"])
    ctx = RetrievedContext(repo_id="pallets_click", request=req.request, total_chars=0)
    check = CheckResult(
        name="patch_apply",
        status="passed",
        duration_sec=0.05,
        summary="Clean apply",
        files=["src/click/core.py"],
    )
    report = ValidationReport(
        proposal_id="prop-1",
        overall_status="all executed checks passed",
        checks=[check],
        changed_files=["src/click/core.py"],
    )
    proposal = Proposal(
        proposal_id="prop-1",
        repo_id="pallets_click",
        request=req.request,
        target_files=req.target_files,
        diff="--- a/src/click/core.py\n+++ b/src/click/core.py\n",
        validation=report,
    )
    decision = ReviewDecision(action="reject", note="Needs unit test")

    store.save_proposal(proposal)
    loaded = store.get_proposal("pallets_click", "prop-1")
    assert loaded is not None
    assert loaded.proposal_id == "prop-1"
    assert loaded.validation is not None
    assert loaded.validation.overall_status == "all executed checks passed"
    assert len(store.list_proposals("pallets_click")) == 1

    store.append_decision_log("pallets_click", decision.model_dump())
    assert len(store.list_decisions("pallets_click")) == 1

    # Verify isolation: no core result/graph files written
    repo_root = tmp_path / "pallets_click"
    assert not (repo_root / "risk.json").exists()
    assert not (repo_root / "graph.json").exists()
    assert (repo_root / "codegen" / "proposals" / "prop-1.json").is_file()

    with pytest.raises(ValueError, match="Invalid repo_id"):
        store.repo_codegen_dir("../escape")
    with pytest.raises(ValueError, match="Invalid proposal_id"):
        store.get_proposal("pallets_click", "../escape")
