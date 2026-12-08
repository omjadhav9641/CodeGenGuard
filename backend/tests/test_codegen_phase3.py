import importlib
import json
from pathlib import Path
from fastapi.testclient import TestClient
import pytest

import backend.app.main as main_mod
from backend.app.codegen.diff_utils import check_diff_safety, parse_unified_diff
from backend.app.codegen.models import ChangeRequest
from backend.app.codegen.proposer import generate_change_proposal
from backend.tests.test_codegen_phase2 import _build_temp_analyzed_repo


def test_diff_safety_refuses_dangerous_or_oversized_patches():
    bad_cases = [
        ("empty", "", 5, 500),
        (
            "git_dir",
            "--- a/.git/config\n+++ b/.git/config\n@@ -1,1 +1,1 @@\n-a\n+b\n",
            5,
            500,
        ),
        (
            "traversal",
            "--- a/../../etc/passwd\n+++ b/../../etc/passwd\n@@ -1,1 +1,1 @@\n-a\n+b\n",
            5,
            500,
        ),
        (
            "absolute",
            "--- a//etc/hosts\n+++ b//etc/hosts\n@@ -1,1 +1,1 @@\n-a\n+b\n",
            5,
            500,
        ),
        (
            "env_file",
            "--- a/.env\n+++ b/.env\n@@ -1,1 +1,1 @@\n-KEY=1\n+KEY=2\n",
            5,
            500,
        ),
        (
            "env_local",
            "--- a/frontend/.env.local\n+++ b/frontend/.env.local\n@@ -1,1 +1,1 @@\n-A=1\n+A=2\n",
            5,
            500,
        ),
        (
            "private_key",
            "--- a/certs/server.pem\n+++ b/certs/server.pem\n@@ -1,1 +1,1 @@\n-a\n+b\n",
            5,
            500,
        ),
        (
            "binary",
            "diff --git a/img.png b/img.png\nGIT binary patch\nliteral 4\n",
            5,
            500,
        ),
        (
            "too_many_files",
            "--- a/f1.py\n+++ b/f1.py\n@@ -1 +1 @@\n-1\n+2\n"
            "--- a/f2.py\n+++ b/f2.py\n@@ -1 +1 @@\n-1\n+2\n",
            1,
            500,
        ),
        (
            "too_many_lines",
            "--- a/f1.py\n+++ b/f1.py\n@@ -1,2 +1,4 @@\n-1\n+2\n+3\n+4\n",
            5,
            2,
        ),
    ]
    for label, diff_txt, max_f, max_l in bad_cases:
        parsed = parse_unified_diff(diff_txt)
        violations = check_diff_safety(parsed, max_files=max_f, max_diff_lines=max_l)
        assert violations, f"Expected violation for case '{label}'"


def test_propose_missing_api_key_returns_503(tmp_path, monkeypatch):
    data_dir, repo_id = _build_temp_analyzed_repo(tmp_path)
    monkeypatch.setenv("LLM_API_KEY", "")
    with pytest.raises(RuntimeError, match="LLM_API_KEY is not configured"):
        generate_change_proposal(repo_id, data_dir, ChangeRequest(request="Add docstring"))

    from backend.app import config as app_config
    orig_data_dir = app_config.DATA_DIR
    try:
        monkeypatch.setenv("CODEGEN_ENABLED", "true")
        monkeypatch.setattr(app_config, "DATA_DIR", data_dir)
        reloaded = importlib.reload(main_mod)
        client = TestClient(reloaded.app)
        resp = client.post(f"/repos/{repo_id}/codegen/propose", json={"request": "Add docstring"})
        assert resp.status_code == 503
    finally:
        monkeypatch.setattr(app_config, "DATA_DIR", orig_data_dir)
        monkeypatch.setenv("CODEGEN_ENABLED", "false")
        importlib.reload(main_mod)


def test_propose_repairs_bad_diff_and_preserves_original_repo(tmp_path, monkeypatch):
    data_dir, repo_id = _build_temp_analyzed_repo(tmp_path)
    auth_file = data_dir / "repos" / repo_id / "src" / "auth.py"
    original_content = auth_file.read_text(encoding="utf-8")

    monkeypatch.setenv("LLM_API_KEY", "test-fake-key-for-mock")
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("LLM_MODEL", "gemini-2.5-flash")

    bad_diff = (
        "--- a/src/auth.py\n"
        "+++ b/src/auth.py\n"
        "@@ -4,5 +4,5 @@\n"
        " def verify_token(token: str) -> bool:\n"
        "-    return NON_EXISTENT_LINE\n"
        "+    return False\n"
    )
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

    seen_prompts = []
    responses = [
        json.dumps({"explanation": "Bad attempt", "assumptions": ["none"], "diff": bad_diff}),
        json.dumps({"explanation": "Strip whitespace before token check", "assumptions": ["token is str"], "diff": good_diff}),
    ]

    def _fake_llm(system_prompt, user_message, **kwargs):
        seen_prompts.append(user_message)
        return responses.pop(0)

    monkeypatch.setattr("backend.app.codegen.proposer.call_llm_with_system", _fake_llm)

    proposal = generate_change_proposal(
        repo_id,
        data_dir,
        ChangeRequest(request="Strip whitespace before validating token in src/auth.py", target_files=["src/auth.py"]),
    )

    assert proposal.status == "proposed"
    assert len(proposal.attempts) == 2
    assert proposal.attempts[0]["status"] == "apply_check_failed"
    assert proposal.attempts[1]["status"] == "passed"
    assert "git apply --check failed" in seen_prompts[1]
    assert proposal.changed_files == ["src/auth.py"]
    assert proposal.diff_stats["added_lines"] == 1
    assert auth_file.read_text(encoding="utf-8") == original_content


def test_propose_records_invalid_after_exhausting_repairs(tmp_path, monkeypatch):
    data_dir, repo_id = _build_temp_analyzed_repo(tmp_path)
    monkeypatch.setenv("LLM_API_KEY", "test-fake-key-for-mock")

    env_diff = "--- a/.env\n+++ b/.env\n@@ -1,1 +1,1 @@\n-A=1\n+A=2\n"
    monkeypatch.setattr(
        "backend.app.codegen.proposer.call_llm_with_system",
        lambda *args, **kwargs: json.dumps({"explanation": "edit env", "assumptions": [], "diff": env_diff}),
    )

    proposal = generate_change_proposal(repo_id, data_dir, ChangeRequest(request="Edit env"))
    assert proposal.status == "invalid"
    assert len(proposal.attempts) == 3
    assert all(a["status"] == "safety_or_parse_failed" for a in proposal.attempts)
    assert "refused" in proposal.explanation.lower()


def test_propose_on_real_pallets_click_repo_with_mocked_llm(monkeypatch, tmp_path):
    from backend.app import config as app_config

    click_repo = app_config.DATA_DIR / "repos" / "pallets_click"
    assert (click_repo / "src" / "click" / "__init__.py").is_file()

    # Copy pallets_click metadata into tmp_path data_dir while pointing repo_input to real clone
    from backend.app.storage import get_graph_store, get_result_store

    src_rs = get_result_store(app_config.DATA_DIR)
    src_gs = get_graph_store(app_config.DATA_DIR)
    dst_rs = get_result_store(tmp_path)
    dst_gs = get_graph_store(tmp_path)
    dst_rs.save_status("pallets_click", str(click_repo), "done", "Complete")
    dst_rs.save_risk_results("pallets_click", src_rs.get_risk_results("pallets_click") or [])
    dst_gs.save_graph("pallets_click", src_gs.get_graph("pallets_click") or {"nodes": [], "links": []})

    init_lines = (click_repo / "src" / "click" / "__init__.py").read_text(encoding="utf-8").splitlines()
    target_line = init_lines[0]
    real_patch = (
        "--- a/src/click/__init__.py\n"
        "+++ b/src/click/__init__.py\n"
        "@@ -1,2 +1,3 @@\n"
        f" {target_line}\n"
        "+# CodeGenGuard verification comment\n"
        f" {init_lines[1]}\n"
    )

    monkeypatch.setenv("LLM_API_KEY", "test-fake-key-for-mock")
    monkeypatch.setattr(
        "backend.app.codegen.proposer.call_llm_with_system",
        lambda *args, **kwargs: json.dumps(
            {
                "explanation": "Add header note to click package init",
                "assumptions": ["First two lines unchanged"],
                "diff": real_patch,
            }
        ),
    )

    proposal = generate_change_proposal(
        "pallets_click",
        tmp_path,
        ChangeRequest(request="Add a header comment to src/click/__init__.py", target_files=["src/click/__init__.py"]),
    )
    assert proposal.status == "proposed"
    assert proposal.changed_files == ["src/click/__init__.py"]
    assert proposal.attempts[0]["status"] == "passed"
    # Verify real clone was never modified
    assert "# CodeGenGuard verification comment" not in (click_repo / "src" / "click" / "__init__.py").read_text(encoding="utf-8")
