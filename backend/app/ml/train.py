from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    average_precision_score,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier

try:
    from backend.app.ml.dataset import LABEL_WINDOW_DAYS, build_repo_snapshot_dataset
except ImportError:
    from app.ml.dataset import LABEL_WINDOW_DAYS, build_repo_snapshot_dataset

VARIANT_FEATURES: Dict[str, List[str]] = {
    "A_heuristic": ["heuristic_score"],
    "B_metrics_only": ["loc", "cc_avg", "cc_max"],
    "C_metrics_git": [
        "loc",
        "cc_avg",
        "cc_max",
        "churn",
        "commit_count",
        "contributors",
        "age_days",
        "bug_fix_commits",
    ],
    "D_metrics_git_graph": [
        "loc",
        "cc_avg",
        "cc_max",
        "churn",
        "commit_count",
        "contributors",
        "age_days",
        "bug_fix_commits",
        "in_degree",
        "out_degree",
        "pagerank",
    ],
}

VARIANT_LABELS: Dict[str, str] = {
    "A_heuristic": "A) Heuristic Score (existing)",
    "B_metrics_only": "B) Metrics-Only",
    "C_metrics_git": "C) Metrics + Git History",
    "D_metrics_git_graph": "D) Metrics + Git + Dependency Graph",
}


def temporal_train_test_split(
    df: pd.DataFrame,
    train_fraction: float = 0.7,
    embargo_days: int = LABEL_WINDOW_DAYS,
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """
    Split each repo's snapshots strictly chronologically without shuffling.
    Enforces an embargo >= embargo_days between the last train snapshot and the
    first temporal test snapshot so train 90-day labels cannot overlap test features.
    """
    train_parts: List[pd.DataFrame] = []
    test_parts: List[pd.DataFrame] = []

    embargo_secs = embargo_days * 86400.0
    for _, repo_df in df.groupby("repo_id", sort=False):
        unique_ts = sorted(repo_df["snapshot_ts"].unique())
        if len(unique_ts) < 2:
            train_parts.append(repo_df)
            continue

        split_idx = max(1, min(len(unique_ts) - 1, int(round(len(unique_ts) * train_fraction))))
        train_cutoff_ts = unique_ts[split_idx - 1]

        repo_train = repo_df[repo_df["snapshot_ts"] <= train_cutoff_ts]
        repo_test = repo_df[repo_df["snapshot_ts"] >= train_cutoff_ts + embargo_secs]

        # If spacing was tighter than embargo_days, move cutoff earlier to preserve embargo
        if repo_test.empty:
            for idx in range(split_idx - 1, 0, -1):
                candidate_cutoff = unique_ts[idx - 1]
                candidate_test = repo_df[repo_df["snapshot_ts"] >= candidate_cutoff + embargo_secs]
                if not candidate_test.empty:
                    repo_train = repo_df[repo_df["snapshot_ts"] <= candidate_cutoff]
                    repo_test = candidate_test
                    break

        train_parts.append(repo_train)
        if not repo_test.empty:
            test_parts.append(repo_test)

    train_df = pd.concat(train_parts, ignore_index=True) if train_parts else pd.DataFrame()
    test_df = pd.concat(test_parts, ignore_index=True) if test_parts else pd.DataFrame()
    return train_df, test_df


def compute_binary_metrics(
    y_true: np.ndarray,
    y_prob: np.ndarray,
    threshold: float = 0.5,
) -> Dict[str, Any]:
    """Compute precision, recall, F1, ROC-AUC, PR-AUC on binary predictions."""
    y_true = np.asarray(y_true, dtype=int)
    y_prob = np.asarray(y_prob, dtype=float)
    y_pred = (y_prob >= threshold).astype(int)

    n_samples = int(len(y_true))
    n_pos = int(y_true.sum())
    has_both_classes = n_samples > 0 and 0 < n_pos < n_samples

    roc_auc = float(roc_auc_score(y_true, y_prob)) if has_both_classes else 0.0
    pr_auc = float(average_precision_score(y_true, y_prob)) if n_pos > 0 else 0.0

    return {
        "num_samples": n_samples,
        "num_positives": n_pos,
        "positive_rate": round(n_pos / n_samples, 4) if n_samples else 0.0,
        "threshold": threshold,
        "precision": round(float(precision_score(y_true, y_pred, zero_division=0)), 4),
        "recall": round(float(recall_score(y_true, y_pred, zero_division=0)), 4),
        "f1": round(float(f1_score(y_true, y_pred, zero_division=0)), 4),
        "roc_auc": round(roc_auc, 4),
        "pr_auc": round(pr_auc, 4),
    }


def _extract_feature_importances(model: Any, feature_names: List[str]) -> Dict[str, float]:
    """Extract normalized feature importances summing to 1.0."""
    raw: Optional[np.ndarray] = None
    if isinstance(model, Pipeline) and "clf" in model.named_steps:
        clf = model.named_steps["clf"]
        if hasattr(clf, "coef_"):
            raw = np.abs(clf.coef_[0])
    elif hasattr(model, "feature_importances_"):
        raw = np.asarray(model.feature_importances_, dtype=float)

    if raw is None or len(raw) != len(feature_names):
        return {f: 0.0 for f in feature_names}

    total = float(raw.sum())
    if total <= 0:
        return {f: 0.0 for f in feature_names}
    return {
        f: round(float(v / total), 4)
        for f, v in sorted(zip(feature_names, raw), key=lambda kv: kv[1], reverse=True)
    }


def _build_models(scale_pos_weight: float) -> Dict[str, Any]:
    return {
        "LogisticRegression": Pipeline(
            [
                ("scaler", StandardScaler()),
                (
                    "clf",
                    LogisticRegression(
                        class_weight="balanced",
                        max_iter=1000,
                        random_state=42,
                    ),
                ),
            ]
        ),
        "RandomForest": RandomForestClassifier(
            n_estimators=200,
            max_depth=8,
            min_samples_leaf=5,
            class_weight="balanced_subsample",
            random_state=42,
            n_jobs=-1,
        ),
        "XGBoost": XGBClassifier(
            n_estimators=200,
            max_depth=4,
            learning_rate=0.05,
            subsample=0.8,
            colsample_bytree=0.8,
            scale_pos_weight=scale_pos_weight,
            eval_metric="logloss",
            random_state=42,
            n_jobs=-1,
        ),
    }


def train_and_evaluate_experiments(
    train_df: pd.DataFrame,
    temporal_test_df: pd.DataFrame,
    unseen_test_df: Optional[pd.DataFrame],
    experiments_dir: Path,
    training_repos: List[str],
    unseen_repo: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Evaluate Variant A (heuristic) and train/compare LogisticRegression, RandomForest,
    and XGBoost across Variants B, C, and D. Persists best model + results.json.
    """
    experiments_dir.mkdir(parents=True, exist_ok=True)
    if train_df.empty or temporal_test_df.empty:
        raise ValueError("Both train_df and temporal_test_df must be non-empty.")

    y_train = train_df["label"].to_numpy(dtype=int)
    pos = int((y_train == 1).sum())
    neg = int((y_train == 0).sum())
    scale_pos_weight = float(neg / pos) if pos > 0 else 1.0

    y_temp = temporal_test_df["label"].to_numpy(dtype=int)
    has_unseen = unseen_test_df is not None and not unseen_test_df.empty
    y_unseen = unseen_test_df["label"].to_numpy(dtype=int) if has_unseen else np.array([])

    comparisons: List[Dict[str, Any]] = []

    # Variant A: Existing heuristic score baseline (threshold 0.33 = Medium/High risk)
    heur_temp_prob = temporal_test_df["heuristic_score"].to_numpy(dtype=float)
    heur_entry: Dict[str, Any] = {
        "variant": "A_heuristic",
        "variant_label": VARIANT_LABELS["A_heuristic"],
        "model_name": "HeuristicFormula",
        "features": VARIANT_FEATURES["A_heuristic"],
        "temporal_test": compute_binary_metrics(y_temp, heur_temp_prob, threshold=0.33),
        "unseen_repo_test": (
            compute_binary_metrics(
                y_unseen,
                unseen_test_df["heuristic_score"].to_numpy(dtype=float),
                threshold=0.33,
            )
            if has_unseen
            else None
        ),
        "feature_importances": {
            "complexity": 0.30,
            "churn": 0.25,
            "dependents": 0.20,
            "bug_fix_commits": 0.15,
            "contributors": 0.10,
        },
    }
    comparisons.append(heur_entry)

    best_candidate: Optional[Dict[str, Any]] = None
    best_model_obj: Any = None
    best_key = (-1.0, -1.0, -1.0)

    for variant_key in ("B_metrics_only", "C_metrics_git", "D_metrics_git_graph"):
        features = VARIANT_FEATURES[variant_key]
        X_train = train_df[features].to_numpy(dtype=float)
        X_temp = temporal_test_df[features].to_numpy(dtype=float)
        X_unseen = unseen_test_df[features].to_numpy(dtype=float) if has_unseen else None

        for model_name, clf in _build_models(scale_pos_weight).items():
            clf.fit(X_train, y_train)
            temp_prob = clf.predict_proba(X_temp)[:, 1]
            temp_metrics = compute_binary_metrics(y_temp, temp_prob, threshold=0.5)

            unseen_metrics = None
            if has_unseen and X_unseen is not None:
                unseen_prob = clf.predict_proba(X_unseen)[:, 1]
                unseen_metrics = compute_binary_metrics(y_unseen, unseen_prob, threshold=0.5)

            importances = _extract_feature_importances(clf, features)
            entry = {
                "variant": variant_key,
                "variant_label": VARIANT_LABELS[variant_key],
                "model_name": model_name,
                "features": features,
                "temporal_test": temp_metrics,
                "unseen_repo_test": unseen_metrics,
                "feature_importances": importances,
            }
            comparisons.append(entry)

            score_key = (
                temp_metrics["pr_auc"],
                unseen_metrics["pr_auc"] if unseen_metrics else 0.0,
                temp_metrics["roc_auc"],
            )
            if score_key > best_key:
                best_key = score_key
                best_candidate = entry
                best_model_obj = clf

    trained_at = datetime.now(timezone.utc).isoformat()
    model_path = experiments_dir / "best_risk_model.joblib"
    if best_model_obj is not None and best_candidate is not None:
        joblib.dump(
            {
                "model": best_model_obj,
                "variant": best_candidate["variant"],
                "variant_label": best_candidate["variant_label"],
                "model_name": best_candidate["model_name"],
                "features": best_candidate["features"],
                "feature_importances": best_candidate["feature_importances"],
                "trained_at": trained_at,
                "training_repos": training_repos,
                "unseen_test_repo": unseen_repo,
                "label_definition": (
                    f"1 if file received a bug-fix commit (fix/bug/patch/error/issue) "
                    f"within {LABEL_WINDOW_DAYS} days after snapshot T, else 0"
                ),
            },
            model_path,
        )

    results_payload: Dict[str, Any] = {
        "trained_at": trained_at,
        "selection_criterion": "Highest temporal_test PR-AUC (tie-broken by unseen_repo_test PR-AUC, then temporal_test ROC-AUC)",
        "label_definition": (
            f"Binary label = 1 if file received a bug-fix commit matching "
            f"(fix|bug|patch|error|issue) in the next {LABEL_WINDOW_DAYS} days after snapshot T, else 0."
        ),
        "temporal_split": {
            "method": "Per-repo chronological split with >= 90-day embargo between last train snapshot and first test snapshot (no random shuffle)",
            "training_repos": training_repos,
            "unseen_test_repo": unseen_repo,
            "train_samples": int(len(train_df)),
            "train_positives": pos,
            "train_positive_rate": round(pos / len(train_df), 4) if len(train_df) else 0.0,
            "scale_pos_weight": round(scale_pos_weight, 4),
            "temporal_test_samples": int(len(temporal_test_df)),
            "temporal_test_positives": int(y_temp.sum()),
            "unseen_test_samples": int(len(unseen_test_df)) if has_unseen and unseen_test_df is not None else 0,
            "unseen_test_positives": int(y_unseen.sum()) if has_unseen else 0,
        },
        "best_model": best_candidate,
        "best_model_path": str(model_path),
        "comparisons": comparisons,
    }

    (experiments_dir / "results.json").write_text(
        json.dumps(results_payload, indent=2), encoding="utf-8"
    )
    return results_payload


def run_training_pipeline(
    data_dir: Path,
    train_repos: List[str],
    unseen_repo: str,
    num_snapshots: int = 8,
) -> Dict[str, Any]:
    """Build temporal snapshot datasets from cloned repos in data_dir/repos and run ML experiments."""
    repos_dir = data_dir / "repos"
    train_dfs: List[pd.DataFrame] = []
    for repo_id in train_repos:
        r_path = repos_dir / repo_id
        if not r_path.is_dir():
            raise FileNotFoundError(f"Training repository '{repo_id}' not found at {r_path}")
        df_r = build_repo_snapshot_dataset(r_path, repo_id, num_snapshots=num_snapshots)
        if not df_r.empty:
            train_dfs.append(df_r)

    if not train_dfs:
        raise RuntimeError("No snapshot rows generated for training repositories.")

    combined_train_source = pd.concat(train_dfs, ignore_index=True)
    train_df, temporal_test_df = temporal_train_test_split(combined_train_source)

    unseen_path = repos_dir / unseen_repo
    unseen_df: Optional[pd.DataFrame] = None
    if unseen_path.is_dir():
        unseen_df = build_repo_snapshot_dataset(unseen_path, unseen_repo, num_snapshots=max(4, num_snapshots // 2))

    experiments_dir = data_dir / "experiments"
    return train_and_evaluate_experiments(
        train_df=train_df,
        temporal_test_df=temporal_test_df,
        unseen_test_df=unseen_df,
        experiments_dir=experiments_dir,
        training_repos=train_repos,
        unseen_repo=unseen_repo if unseen_df is not None and not unseen_df.empty else None,
    )
