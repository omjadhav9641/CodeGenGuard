from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess

from fastapi.testclient import TestClient

from backend.app.main import app, DATA_DIR
from backend.app.ml.dataset import build_repo_snapshot_dataset
from backend.app.ml.predict import predict_repo_ml_risk
from backend.app.ml.train import temporal_train_test_split, train_and_evaluate_experiments


def _git_commit(repo: Path, dt: datetime, message: str) -> None:
    env = os.environ.copy()
    iso = dt.isoformat()
    env["GIT_AUTHOR_DATE"] = iso
    env["GIT_COMMITTER_DATE"] = iso
    subprocess.run(["git", "add", "."], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", message],
        cwd=str(repo),
        env=env,
        check=True,
        capture_output=True,
    )


def test_snapshot_dataset_no_leakage_and_90day_labels(tmp_path):
    repo = tmp_path / "ml_repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=str(repo), check=True, capture_output=True)

    t0 = datetime(2024, 1, 1, tzinfo=timezone.utc)
    (repo / "buggy.py").write_text("def a(x):\n    return x + 1\n", encoding="utf-8")
    (repo / "stable.py").write_text("def b():\n    return 42\n", encoding="utf-8")
    _git_commit(repo, t0, "Initial commit")

    # Snapshot T1 = 2024-03-01 (day 60). Future 90d window is (2024-03-01, 2024-05-30].
    # A bug-fix on buggy.py on day 80 (within 90d) should make label=1 at T1,
    # while feature commit on stable.py keeps label=0 at T1.
    _git_commit_dt1 = t0 + timedelta(days=80)
    (repo / "buggy.py").write_text("def a(x):\n    if x < 0:\n        return 0\n    return x + 1\n", encoding="utf-8")
    _git_commit(repo, _git_commit_dt1, "Fix negative input bug in buggy.py")

    (repo / "stable.py").write_text("def b():\n    return 43\n", encoding="utf-8")
    _git_commit(repo, t0 + timedelta(days=90), "Update constant in stable.py")

    # Later commit far beyond T1+90d (day 220) to verify T2 features & horizon
    (repo / "buggy.py").write_text("def a(x):\n    return x + 2\n", encoding="utf-8")
    _git_commit(repo, t0 + timedelta(days=220), "Refactor a()")

    t1 = t0 + timedelta(days=60)
    t2 = t0 + timedelta(days=120)
    df = build_repo_snapshot_dataset(repo, "ml_repo", snapshot_dates=[t1, t2])

    assert not df.empty
    t1_rows = df[df["snapshot_index"] == 0].set_index("file")
    # At T1 (day 60), buggy.py had only 1 commit and 0 bug_fix_commits so far (no leakage from day 80)
    assert t1_rows.loc["buggy.py", "commit_count"] == 1
    assert t1_rows.loc["buggy.py", "bug_fix_commits"] == 0
    assert t1_rows.loc["buggy.py", "label"] == 1
    assert t1_rows.loc["stable.py", "label"] == 0

    t2_rows = df[df["snapshot_index"] == 1].set_index("file")
    # At T2 (day 120), buggy.py now sees day-80 fix commit in its past features,
    # and has no bug-fix in (day 120, day 210] -> label=0
    assert t2_rows.loc["buggy.py", "bug_fix_commits"] == 1
    assert t2_rows.loc["buggy.py", "label"] == 0


def test_temporal_split_enforces_embargo(tmp_path):
    import pandas as pd

    base = datetime(2024, 1, 1, tzinfo=timezone.utc)
    rows = []
    for i, day in enumerate([0, 120, 240, 360, 480]):
        ts = (base + timedelta(days=day)).timestamp()
        for j in range(4):
            rows.append(
                {
                    "repo_id": "r1",
                    "snapshot_index": i,
                    "snapshot_ts": ts,
                    "file": f"f{j}.py",
                    "loc": 20 + j * 10,
                    "cc_avg": 1.0 + j,
                    "cc_max": 2.0 + j,
                    "churn": 10 * (i + 1) + j,
                    "commit_count": i + 1,
                    "contributors": 1 + (j % 2),
                    "age_days": float(day),
                    "bug_fix_commits": j % 2,
                    "in_degree": j,
                    "out_degree": 1,
                    "pagerank": 0.25,
                    "heuristic_score": 0.2 * j,
                    "label": 1 if (j % 2 == 1) else 0,
                }
            )
    df = pd.DataFrame(rows)
    train_df, test_df = temporal_train_test_split(df, train_fraction=0.6, embargo_days=90)
    assert not train_df.empty
    assert not test_df.empty
    assert test_df["snapshot_ts"].min() - train_df["snapshot_ts"].max() >= 90 * 86400

    exp_dir = tmp_path / "experiments"
    res = train_and_evaluate_experiments(
        train_df=train_df,
        temporal_test_df=test_df,
        unseen_test_df=test_df,
        experiments_dir=exp_dir,
        training_repos=["r1"],
        unseen_repo="r1",
    )
    assert (exp_dir / "best_risk_model.joblib").is_file()
    assert (exp_dir / "results.json").is_file()
    # 1 heuristic + 3 variants * 3 models = 10 comparisons
    assert len(res["comparisons"]) == 10

    preds = predict_repo_ml_risk(
        "r1",
        [
            {
                "file": "f1.py",
                "loc": 30,
                "cc_avg": 2.0,
                "cc_max": 3.0,
                "churn": 50,
                "commit_count": 4,
                "contributor_count": 2,
                "bug_fix_commits": 1,
                "in_degree": 1,
                "out_degree": 1,
                "pagerank": 0.25,
                "risk_score": 0.5,
                "risk_category": "Medium",
            }
        ],
        exp_dir / "best_risk_model.joblib",
    )
    assert preds["model_available"] is True
    assert preds["is_model_estimate"] is True
    assert 0.0 <= preds["files"][0]["ml_probability"] <= 1.0


def test_predict_without_model_returns_clear_message(tmp_path):
    res = predict_repo_ml_risk("any_repo", [], tmp_path / "missing.joblib")
    assert res["model_available"] is False
    assert "No trained ML model" in res["message"]
    assert res["files"] == []


def test_risk_ml_endpoint_does_not_fake_when_model_missing(monkeypatch, tmp_path):
    # Point DATA_DIR check for model to missing path via monkeypatching DATA_DIR
    import backend.app.main as main_mod

    monkeypatch.setattr(main_mod, "DATA_DIR", tmp_path)
    client = TestClient(app)
    res = client.get("/repos/pallets_click/risk-ml")
    assert res.status_code == 200
    body = res.json()
    assert body["model_available"] is False
    assert body["files"] == []
