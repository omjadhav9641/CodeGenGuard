from pathlib import Path

from scripts.evaluate_impact import evaluate_repo_impact
from scripts.evaluate_rag import evaluate_rag_questions


def test_evaluate_impact_on_existing_repo():
    data_dir = Path("data")
    if (data_dir / "pallets_click" / "graph.json").is_file() and (
        data_dir / "repos" / "pallets_click" / ".git"
    ).exists():
        res = evaluate_repo_impact("pallets_click", data_dir=data_dir, max_commits=50)
        assert res["repo_id"] == "pallets_click"
        assert res["commits_evaluated"] > 0
        assert 0.0 <= res["mean_precision"] <= 1.0
        assert 0.0 <= res["mean_recall"] <= 1.0
        assert 0.0 <= res["hit_rate_at_5"] <= 1.0


def test_evaluate_rag_subset_on_flask(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    data_dir = Path("data")
    if (data_dir / "pallets_flask" / "risk.json").is_file():
        subset = [
            {
                "id": 1,
                "question": "Which files have the highest risk?",
                "expected_type": "risk",
                "expected_sources": ["src/flask/app.py"],
            },
            {
                "id": 2,
                "question": "What depends on src/flask/app.py?",
                "expected_type": "impact",
                "expected_sources": ["src/flask/app.py"],
            },
        ]
        res = evaluate_rag_questions("pallets_flask", data_dir=data_dir, questions=subset)
        assert res["total_questions"] == 2
        assert res["correct_source_count"] == 2
        assert res["unsupported_claim_count"] == 0
