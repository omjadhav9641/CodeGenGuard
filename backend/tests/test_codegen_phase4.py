import importlib
from fastapi.testclient import TestClient
import pytest

import backend.app.main as main_mod
from backend.app.codegen.models import Proposal
from backend.app.codegen.store import CodegenStore
from backend.app.codegen.validators import validate_proposal
from backend.app.storage import get_graph_store, get_result_store
from backend.tests.test_codegen_phase2 import _build_temp_analyzed_repo


def _check_map(report):
    return {c.name: c for c in report.checks}


def test_validate_passing_patch_and_mocked_sandbox(tmp_path, monkeypatch):
    data_dir, repo_id = _build_temp_analyzed_repo(tmp_path)
    monkeypatch.setenv("CODEGEN_SANDBOX", "off")

    good_diff = (
        "--- a/src/auth.py\n"
        "+++ b/src/auth.py\n"
        "@@ -4,5 +4,6 @@\n"
        " def verify_token(token: str) -> bool:\n"
        '     """Verify a bearer token."""\n'
        "+    token = token.strip()\n"
        "     if not token:\n"
        '         raise ValueError("empty token")\n'
        "     return len(token) > 10\n"
    )
    store = CodegenStore(data_dir)
    store.save_proposal(
        Proposal(
            proposal_id="prop_pass",
            repo_id=repo_id,
            request="Strip whitespace in verify_token",
            diff=good_diff,
            changed_files=["src/auth.py"],
        )
    )

    report = validate_proposal(repo_id, "prop_pass", data_dir)
    by_name = _check_map(report)
    assert by_name["patch_apply"].status == "passed"
    assert by_name["syntax"].status == "passed"
    assert by_name["static_analysis"].status == "passed"
    assert by_name["impact_risk"].status == "passed"
    assert by_name["impact_risk"].details["blast_radius"]["src/auth.py"]["total_impacted"] >= 2
    assert by_name["tests"].status == "skipped"
    assert "sandbox" in (by_name["tests"].reason or "").lower()
    assert report.overall_status == "some checks skipped"
    assert "does not guarantee" in report.disclaimer.lower()

    # Now verify sandboxed test runner parsing & overall_status when sandbox + ruff succeed
    monkeypatch.setenv("CODEGEN_SANDBOX", "docker")
    monkeypatch.setattr(
        "backend.app.codegen.validators.sandbox_checks.check_sandbox_availability",
        lambda mode, image=None: {"ready": True, "reason": None},
    )
    monkeypatch.setattr(
        "backend.app.codegen.validators.sandbox_checks.run_in_docker_sandbox",
        lambda **kwargs: {"returncode": 0, "timed_out": False, "output": "2 passed in 0.12s"},
    )
    monkeypatch.setattr(
        "backend.app.codegen.validators.lint.shutil.which",
        lambda name: None,
    )
    report2 = validate_proposal(repo_id, "prop_pass", data_dir)
    by_name2 = _check_map(report2)
    assert by_name2["tests"].status == "passed"
    assert by_name2["tests"].details["counts"]["passed"] == 2
    assert report2.sandbox_used is True


def test_validate_broken_syntax_patch_fails_syntax_and_preserves_repo(tmp_path, monkeypatch):
    data_dir, repo_id = _build_temp_analyzed_repo(tmp_path)
    monkeypatch.setenv("CODEGEN_SANDBOX", "off")
    auth_path = data_dir / "repos" / repo_id / "src" / "auth.py"
    original_src = auth_path.read_text(encoding="utf-8")

    broken_diff = (
        "--- a/src/auth.py\n"
        "+++ b/src/auth.py\n"
        "@@ -4,5 +4,6 @@\n"
        " def verify_token(token: str) -> bool:\n"
        '     """Verify a bearer token."""\n'
        "+    def broken_syntax(:\n"
        "     if not token:\n"
        '         raise ValueError("empty token")\n'
        "     return len(token) > 10\n"
    )
    store = CodegenStore(data_dir)
    store.save_proposal(
        Proposal(
            proposal_id="prop_syntax_err",
            repo_id=repo_id,
            request="Broken syntax patch",
            diff=broken_diff,
            changed_files=["src/auth.py"],
        )
    )

    report = validate_proposal(repo_id, "prop_syntax_err", data_dir)
    by_name = _check_map(report)
    assert by_name["patch_apply"].status == "passed"
    assert by_name["syntax"].status == "failed"
    assert report.overall_status == "some checks failed"
    assert auth_path.read_text(encoding="utf-8") == original_src


def test_validate_risky_cycle_and_high_smell_patch(tmp_path, monkeypatch):
    data_dir, repo_id = _build_temp_analyzed_repo(tmp_path)
    monkeypatch.setenv("CODEGEN_SANDBOX", "off")

    risky_diff = (
        "--- a/src/auth.py\n"
        "+++ b/src/auth.py\n"
        "@@ -1,4 +1,8 @@\n"
        ' """Authentication helpers."""\n'
        "+from src.service import handle_request\n"
        ' API_TOKEN = "sk-supersecretkey1234567890abcdef"\n'
        " \n"
        "+def bloated_helper(a, b, c, d, e, f, g):\n"
        '+    return handle_request("x") if a else (b, c, d, e, f, g)\n'
        "+\n"
        " def verify_token(token: str) -> bool:\n"
    )
    store = CodegenStore(data_dir)
    store.save_proposal(
        Proposal(
            proposal_id="prop_risky",
            repo_id=repo_id,
            request="Introduce cycle and 7-param helper",
            diff=risky_diff,
            changed_files=["src/auth.py"],
        )
    )

    report = validate_proposal(repo_id, "prop_risky", data_dir)
    by_name = _check_map(report)
    assert by_name["patch_apply"].status == "passed"
    assert by_name["syntax"].status == "passed"
    assert by_name["impact_risk"].status == "failed"
    assert len(by_name["impact_risk"].details["new_cycles"]) >= 1
    assert {"source": "src/auth.py", "target": "src/service.py"} in by_name["impact_risk"].details["added_edges"]
    assert by_name["static_analysis"].status == "failed"
    assert any(s["type"] == "too_many_parameters" for s in report.quality_delta["new_smells"])
    assert report.overall_status == "some checks failed"


def test_validate_endpoint_on_real_pallets_click_high_impact_file(tmp_path, monkeypatch):
    from backend.app import config as app_config

    click_repo = app_config.DATA_DIR / "repos" / "pallets_click"
    core_file = click_repo / "src" / "click" / "core.py"
    if not core_file.is_file():
        pytest.skip("pallets_click clone not present")

    src_rs = get_result_store(app_config.DATA_DIR)
    src_gs = get_graph_store(app_config.DATA_DIR)
    dst_rs = get_result_store(tmp_path)
    dst_gs = get_graph_store(tmp_path)
    dst_rs.save_status("pallets_click", str(click_repo), "done", "Complete")
    dst_rs.save_risk_results("pallets_click", src_rs.get_risk_results("pallets_click") or [])
    dst_rs.save_git_stats("pallets_click", src_rs.get_git_stats("pallets_click") or [])
    dst_rs.save_quality_report("pallets_click", src_rs.get_quality_report("pallets_click") or {})
    dst_gs.save_graph("pallets_click", src_gs.get_graph("pallets_click") or {"nodes": [], "links": []})

    lines = core_file.read_text(encoding="utf-8").splitlines()
    patch = (
        "--- a/src/click/core.py\n"
        "+++ b/src/click/core.py\n"
        "@@ -1,3 +1,4 @@\n"
        f" {lines[0]}\n"
        f" {lines[1]}\n"
        "+# CodeGenGuard validation test comment\n"
        f" {lines[2]}\n"
    )
    CodegenStore(tmp_path).save_proposal(
        Proposal(
            proposal_id="prop_click_core",
            repo_id="pallets_click",
            request="Add comment to core.py",
            diff=patch,
            changed_files=["src/click/core.py"],
        )
    )

    orig_data_dir = app_config.DATA_DIR
    try:
        monkeypatch.setenv("CODEGEN_ENABLED", "true")
        monkeypatch.setenv("CODEGEN_SANDBOX", "off")
        monkeypatch.setattr(app_config, "DATA_DIR", tmp_path)
        reloaded = importlib.reload(main_mod)
        client = TestClient(reloaded.app)

        resp = client.post("/repos/pallets_click/codegen/proposals/prop_click_core/validate")
        assert resp.status_code == 200
        rep = resp.json()
        checks = {c["name"]: c for c in rep["checks"]}
        assert checks["patch_apply"]["status"] == "passed"
        assert checks["syntax"]["status"] == "passed"
        assert checks["static_analysis"]["status"] == "passed"
        assert checks["impact_risk"]["status"] == "passed"
        assert checks["impact_risk"]["details"]["blast_radius"]["src/click/core.py"]["total_impacted"] >= 80
        assert checks["tests"]["status"] == "skipped"
    finally:
        monkeypatch.setattr(app_config, "DATA_DIR", orig_data_dir)
        monkeypatch.setenv("CODEGEN_ENABLED", "false")
        importlib.reload(main_mod)
