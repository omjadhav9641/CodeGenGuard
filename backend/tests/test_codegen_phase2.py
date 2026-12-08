import importlib
from pathlib import Path
from fastapi.testclient import TestClient

import backend.app.main as main_mod
from backend.app.codegen.context import retrieve_codegen_context
from backend.app.codegen.models import ChangeRequest
from backend.app.gitstats import analyze_git_history
from backend.app.graph import build_dependency_graph
from backend.app.ingest import find_source_files
from backend.app.metrics import compute_repo_metrics
from backend.app.quality import compute_repo_quality
from backend.app.risk import compute_repo_risk_scores
from backend.app.storage import get_graph_store, get_result_store


def _build_temp_analyzed_repo(tmp_path: Path):
    data_dir = tmp_path / "data"
    repo_id = "sample_app"
    repo_dir = data_dir / "repos" / repo_id
    (repo_dir / "src").mkdir(parents=True)
    (repo_dir / "tests").mkdir(parents=True)

    (repo_dir / "src" / "auth.py").write_text(
        '"""Authentication helpers."""\n'
        'API_TOKEN = "sk-supersecretkey1234567890abcdef"\n\n'
        "def verify_token(token: str) -> bool:\n"
        '    """Verify a bearer token."""\n'
        "    if not token:\n"
        '        raise ValueError("empty token")\n'
        "    return len(token) > 10\n",
        encoding="utf-8",
    )
    (repo_dir / "src" / "service.py").write_text(
        "from src.auth import verify_token\n\n"
        "def handle_request(token: str) -> str:\n"
        '    """Handle incoming API request."""\n'
        "    if not verify_token(token):\n"
        '        raise PermissionError("invalid")\n'
        '    return "ok"\n',
        encoding="utf-8",
    )
    (repo_dir / "tests" / "test_auth.py").write_text(
        "from src.auth import verify_token\n\n"
        "def test_verify_token_valid():\n"
        '    assert verify_token("abcdefghijk") is True\n',
        encoding="utf-8",
    )

    files = find_source_files(repo_dir)
    metrics = compute_repo_metrics(repo_dir, files)
    git_stats = analyze_git_history(repo_dir, files)
    _, graph_res = build_dependency_graph(repo_dir, files)

    m_map = {m["file"]: m for m in metrics}
    g_map = {g["file"]: g for g in git_stats}
    n_map = graph_res["node_metrics"]
    merged = []
    for p in files:
        s = p.as_posix()
        item = dict(m_map.get(s, {}))
        item.update(g_map.get(s, {}))
        item.update(n_map.get(s, {}))
        merged.append(item)

    risk = compute_repo_risk_scores(merged)
    quality = compute_repo_quality(
        repo_dir,
        files,
        metrics=metrics,
        circular_dependencies=graph_res.get("circular_dependencies", []),
        repo_id=repo_id,
    )

    rs = get_result_store(data_dir)
    gs = get_graph_store(data_dir)
    rs.save_status(repo_id, str(repo_dir), "done", "Complete")
    rs.save_metrics(repo_id, metrics)
    rs.save_git_stats(repo_id, git_stats)
    rs.save_risk_results(repo_id, risk)
    rs.save_quality_report(repo_id, quality)
    gs.save_graph(repo_id, graph_res["graph_data"])
    return data_dir, repo_id


def test_retrieve_context_redacts_secrets_budgets_and_finds_dependents_and_tests(tmp_path):
    data_dir, repo_id = _build_temp_analyzed_repo(tmp_path)
    req = ChangeRequest(
        request="Improve verify_token validation in src/auth.py",
        target_files=["src/auth.py"],
    )
    ctx = retrieve_codegen_context(repo_id, data_dir, req, budget_chars=4000)

    assert ctx.repo_id == repo_id
    assert ctx.redacted is True
    assert ctx.total_chars <= 4000
    assert any(f["file"] == "src/auth.py" for f in ctx.relevant_files)
    assert "tests/test_auth.py" in ctx.related_tests
    assert "src/auth.py" in ctx.dependents
    assert ctx.dependents["src/auth.py"]["total_impacted"] >= 2
    assert "src/auth.py" in ctx.risk_summary
    assert "src/auth.py" in ctx.quality_summary
    assert "src/auth.py" in ctx.git_summary
    assert len(ctx.style_hints) >= 1
    assert len(ctx.sources) >= 1

    # Secret must never appear unredacted in snippets
    joined = "\n".join(s.text for s in ctx.snippets)
    assert "sk-supersecretkey1234567890abcdef" not in joined
    assert "[REDACTED_SECRET]" in joined

    # Must not write to core VectorStore when no index existed
    assert not (data_dir / repo_id / "vectors").exists()


def test_context_endpoint_on_pallets_click_and_error_cases(monkeypatch):
    try:
        monkeypatch.setenv("CODEGEN_ENABLED", "true")
        reloaded = importlib.reload(main_mod)
        client = TestClient(reloaded.app)

        assert client.post("/repos/unknown_repo_xyz/codegen/context", json={"request": "fix bug"}).status_code == 404
        assert client.post("/repos/pallets_click/codegen/context", json={"request": "   "}).status_code == 400

        if (main_mod.DATA_DIR / "pallets_click" / "risk.json").is_file():
            resp = client.post(
                "/repos/pallets_click/codegen/context",
                json={"request": "Handle empty option values cleanly in src/click/core.py"},
            )
            assert resp.status_code == 200
            data = resp.json()
            assert data["repo_id"] == "pallets_click"
            assert any(f["file"] == "src/click/core.py" for f in data["relevant_files"])
            assert data["total_chars"] <= data["budget_chars"]
            assert len(data["related_tests"]) > 0
            assert "src/click/core.py" in data["dependents"]
            assert len(data["sources"]) > 0
    finally:
        monkeypatch.setenv("CODEGEN_ENABLED", "false")
        importlib.reload(main_mod)
