import importlib
from pathlib import Path
import subprocess
from fastapi.testclient import TestClient
import pytest

import backend.app.main as main_mod
from backend.app.codegen.models import Proposal, ReviewDecision
from backend.app.codegen.review import handle_review_decision
from backend.app.codegen.store import CodegenStore
from backend.app.storage import get_graph_store, get_result_store
from backend.tests.test_codegen_phase2 import _build_temp_analyzed_repo


def _seed_proposal(data_dir: Path, repo_id: str, pid: str = "prop_rev1") -> Proposal:
    diff = (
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
    prop = Proposal(
        proposal_id=pid,
        repo_id=repo_id,
        request="Strip whitespace in verify_token",
        diff=diff,
        changed_files=["src/auth.py"],
        revisions=[{"revision": 1, "diff": diff, "changed_files": ["src/auth.py"], "source": "llm"}],
    )
    return CodegenStore(data_dir).save_proposal(prop)


def test_review_edit_revalidates_and_keeps_revision_history(tmp_path, monkeypatch):
    data_dir, repo_id = _build_temp_analyzed_repo(tmp_path)
    monkeypatch.setenv("CODEGEN_SANDBOX", "off")
    _seed_proposal(data_dir, repo_id, "prop_edit")

    # Unsafe edit must be rejected without mutating revision 1
    with pytest.raises(ValueError, match="Edited diff refused"):
        handle_review_decision(
            repo_id,
            "prop_edit",
            ReviewDecision(action="edit", edited_diff="--- a/.env\n+++ b/.env\n@@ -1 +1 @@\n-A=1\n+A=2\n"),
            data_dir,
        )

    edited_diff = (
        "--- a/src/auth.py\n"
        "+++ b/src/auth.py\n"
        "@@ -4,5 +4,6 @@\n"
        " def verify_token(token: str) -> bool:\n"
        '     """Verify a bearer token."""\n'
        "+    token = (token or '').strip()\n"
        "     if not token:\n"
        '         raise ValueError("empty token")\n'
        "     return len(token) > 10\n"
    )
    updated = handle_review_decision(
        repo_id,
        "prop_edit",
        ReviewDecision(action="edit", edited_diff=edited_diff, note="Handle None safely"),
        data_dir,
    )
    assert updated.revision == 2
    assert len(updated.revisions) == 2
    assert updated.status == "validated"
    assert updated.validation is not None
    assert updated.validation.revision == 2
    assert updated.decisions[-1]["action"] == "edit"


def test_review_reject_and_accept_export_branch_copy_without_touching_clone(tmp_path, monkeypatch):
    data_dir, repo_id = _build_temp_analyzed_repo(tmp_path)
    monkeypatch.setenv("CODEGEN_SANDBOX", "off")
    auth_file = data_dir / "repos" / repo_id / "src" / "auth.py"
    original_src = auth_file.read_text(encoding="utf-8")

    _seed_proposal(data_dir, repo_id, "prop_reject")
    rejected = handle_review_decision(
        repo_id,
        "prop_reject",
        ReviewDecision(action="reject", note="Not needed"),
        data_dir,
    )
    assert rejected.status == "rejected"
    assert auth_file.read_text(encoding="utf-8") == original_src

    _seed_proposal(data_dir, repo_id, "prop_accept")
    accepted = handle_review_decision(
        repo_id,
        "prop_accept",
        ReviewDecision(action="accept", create_branch=True, note="Looks clean"),
        data_dir,
    )
    assert accepted.status == "accepted"
    artifacts = accepted.decisions[-1]["artifacts"]
    assert artifacts["applied_to_working_copy"] is False
    assert artifacts["pushed"] is False
    assert Path(artifacts["patch_file"]).is_file()
    assert Path(artifacts["summary_file"]).is_file()
    branch_dir = Path(artifacts["branch_copy_dir"])
    assert branch_dir.is_dir()
    assert "token = token.strip()" in (branch_dir / "src" / "auth.py").read_text(encoding="utf-8")

    # Original clone must remain untouched
    assert auth_file.read_text(encoding="utf-8") == original_src
    assert len(CodegenStore(data_dir).list_decisions(repo_id)) == 2


def test_review_endpoints_on_pallets_click(tmp_path, monkeypatch):
    from backend.app import config as app_config

    click_repo = app_config.DATA_DIR / "repos" / "pallets_click"
    init_file = click_repo / "src" / "click" / "__init__.py"
    if not init_file.is_file():
        pytest.skip("pallets_click clone not present")

    orig_init_src = init_file.read_text(encoding="utf-8")
    src_rs = get_result_store(app_config.DATA_DIR)
    src_gs = get_graph_store(app_config.DATA_DIR)
    dst_rs = get_result_store(tmp_path)
    dst_gs = get_graph_store(tmp_path)
    dst_rs.save_status("pallets_click", str(click_repo), "done", "Complete")
    dst_rs.save_risk_results("pallets_click", src_rs.get_risk_results("pallets_click") or [])
    dst_rs.save_git_stats("pallets_click", src_rs.get_git_stats("pallets_click") or [])
    dst_rs.save_quality_report("pallets_click", src_rs.get_quality_report("pallets_click") or {})
    dst_gs.save_graph("pallets_click", src_gs.get_graph("pallets_click") or {"nodes": [], "links": []})

    lines = orig_init_src.splitlines()
    patch1 = (
        "--- a/src/click/__init__.py\n"
        "+++ b/src/click/__init__.py\n"
        "@@ -1,2 +1,3 @@\n"
        f" {lines[0]}\n"
        "+# Review test comment\n"
        f" {lines[1]}\n"
    )
    CodegenStore(tmp_path).save_proposal(
        Proposal(
            proposal_id="prop_click_rev",
            repo_id="pallets_click",
            request="Add header note",
            diff=patch1,
            changed_files=["src/click/__init__.py"],
            revisions=[{"revision": 1, "diff": patch1, "changed_files": ["src/click/__init__.py"], "source": "llm"}],
        )
    )

    orig_data_dir = app_config.DATA_DIR
    try:
        monkeypatch.setenv("CODEGEN_ENABLED", "true")
        monkeypatch.setenv("CODEGEN_SANDBOX", "off")
        monkeypatch.setattr(app_config, "DATA_DIR", tmp_path)
        reloaded = importlib.reload(main_mod)
        client = TestClient(reloaded.app)

        list_resp = client.get("/repos/pallets_click/codegen/proposals")
        assert list_resp.status_code == 200
        assert len(list_resp.json()) == 1

        detail_resp = client.get("/repos/pallets_click/codegen/proposals/prop_click_rev")
        assert detail_resp.status_code == 200
        assert detail_resp.json()["proposal_id"] == "prop_click_rev"

        assert client.get("/repos/pallets_click/codegen/proposals/missing_id").status_code == 404

        acc_resp = client.post(
            "/repos/pallets_click/codegen/proposals/prop_click_rev/decision",
            json={"action": "accept", "create_branch": True, "note": "Export branch copy"},
        )
        assert acc_resp.status_code == 200
        acc_data = acc_resp.json()
        assert acc_data["status"] == "accepted"
        arts = acc_data["decisions"][-1]["artifacts"]
        assert Path(arts["patch_file"]).is_file()
        assert Path(arts["summary_file"]).is_file()
        branch_check = subprocess.run(
            ["git", "-C", arts["branch_copy_dir"], "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        )
        assert branch_check.stdout.strip() == "codegenguard/prop_click_rev-r1"
        assert init_file.read_text(encoding="utf-8") == orig_init_src
    finally:
        monkeypatch.setattr(app_config, "DATA_DIR", orig_data_dir)
        monkeypatch.setenv("CODEGEN_ENABLED", "false")
        importlib.reload(main_mod)
