from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import joblib
import numpy as np

ESTIMATE_DISCLAIMER = (
    "ML Model Estimate: predicted probability of a bug-fix commit within 90 days, "
    "learned from historical repository snapshots. Treat as probabilistic guidance alongside heuristic risk."
)


def _compute_age_days(first_commit_date: Optional[str], reference_date: Optional[str]) -> float:
    if not first_commit_date:
        return 0.0
    try:
        first_dt = datetime.fromisoformat(first_commit_date)
        if first_dt.tzinfo is None:
            first_dt = first_dt.replace(tzinfo=timezone.utc)
        if reference_date:
            ref_dt = datetime.fromisoformat(reference_date)
            if ref_dt.tzinfo is None:
                ref_dt = ref_dt.replace(tzinfo=timezone.utc)
        else:
            ref_dt = datetime.now(timezone.utc)
        return round(max(0.0, (ref_dt - first_dt).total_seconds() / 86400.0), 2)
    except Exception:
        return 0.0


def _categorize_probability(prob: float) -> str:
    if prob >= 0.66:
        return "High"
    if prob >= 0.33:
        return "Medium"
    return "Low"


def predict_repo_ml_risk(
    repo_id: str,
    file_records: List[Dict[str, Any]],
    model_path: Path,
    reference_date: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Predict per-file ML risk probability using the saved joblib model bundle.
    Never invents fake scores when no trained model exists.
    """
    if not model_path.is_file():
        return {
            "repo_id": repo_id,
            "model_available": False,
            "is_model_estimate": True,
            "message": (
                f"No trained ML model found at '{model_path}'. "
                "Run the ML training pipeline first to generate best_risk_model.joblib."
            ),
            "files": [],
        }

    bundle = joblib.load(model_path)
    model = bundle["model"]
    features: List[str] = bundle["features"]

    if not file_records:
        return {
            "repo_id": repo_id,
            "model_available": True,
            "is_model_estimate": True,
            "estimate_disclaimer": ESTIMATE_DISCLAIMER,
            "model_info": {
                "model_name": bundle.get("model_name"),
                "variant": bundle.get("variant"),
                "variant_label": bundle.get("variant_label"),
                "features": features,
                "trained_at": bundle.get("trained_at"),
                "training_repos": bundle.get("training_repos", []),
            },
            "files": [],
        }

    rows_matrix: List[List[float]] = []
    feature_dicts: List[Dict[str, float]] = []

    for rec in file_records:
        age_days = _compute_age_days(
            rec.get("first_commit_date"),
            reference_date or rec.get("last_commit_date"),
        )
        feat_map = {
            "loc": float(rec.get("loc", 0) or 0),
            "cc_avg": float(rec.get("cc_avg", 0) or 0),
            "cc_max": float(rec.get("cc_max", 0) or 0),
            "churn": float(rec.get("churn", 0) or 0),
            "commit_count": float(rec.get("commit_count", 0) or 0),
            "contributors": float(rec.get("contributor_count", rec.get("contributors", 0)) or 0),
            "age_days": float(rec.get("age_days", age_days) or 0),
            "bug_fix_commits": float(rec.get("bug_fix_commits", 0) or 0),
            "in_degree": float(rec.get("in_degree", 0) or 0),
            "out_degree": float(rec.get("out_degree", 0) or 0),
            "pagerank": float(rec.get("pagerank", 0) or 0),
            "heuristic_score": float(rec.get("risk_score", 0) or 0),
        }
        rows_matrix.append([feat_map[f] for f in features])
        feature_dicts.append({f: feat_map[f] for f in features})

    X = np.asarray(rows_matrix, dtype=float)
    probs = model.predict_proba(X)[:, 1]

    predictions: List[Dict[str, Any]] = []
    for rec, prob, f_dict in zip(file_records, probs, feature_dicts):
        p_val = round(float(prob), 4)
        predictions.append(
            {
                "file": rec["file"],
                "ml_probability": p_val,
                "ml_category": _categorize_probability(p_val),
                "is_model_estimate": True,
                "estimate_label": "Model Estimate (90-day bug-fix probability)",
                "heuristic_score": rec.get("risk_score"),
                "heuristic_category": rec.get("risk_category"),
                "features": f_dict,
            }
        )

    predictions.sort(key=lambda item: (-item["ml_probability"], item["file"]))

    return {
        "repo_id": repo_id,
        "model_available": True,
        "is_model_estimate": True,
        "estimate_disclaimer": ESTIMATE_DISCLAIMER,
        "model_info": {
            "model_name": bundle.get("model_name"),
            "variant": bundle.get("variant"),
            "variant_label": bundle.get("variant_label"),
            "features": features,
            "feature_importances": bundle.get("feature_importances", {}),
            "trained_at": bundle.get("trained_at"),
            "training_repos": bundle.get("training_repos", []),
        },
        "files": predictions,
    }
