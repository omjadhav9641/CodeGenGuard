import json
from pathlib import Path
from typing import Dict, List, Any, Optional

WEIGHTS = {
    "complexity": 0.30,
    "churn": 0.25,
    "dependents": 0.20,
    "bug_fix_commits": 0.15,
    "contributors": 0.10,
}


def compute_repo_risk_scores(
    merged_files: List[Dict[str, Any]],
    output_dir: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    """
    Computes heuristic risk score for every file:
      risk = 0.30*complexity + 0.25*churn + 0.20*dependents + 0.15*bug_fix_commits + 0.10*contributors
    Each factor is min-max normalized to 0..1 across the repository.
    Categorization:
      - High: >= 0.66
      - Medium: >= 0.33
      - Low: < 0.33
    Returns enriched file dictionaries with 'risk_score', 'risk_category', 'risk_factors', 'explanation'.
    """
    if not merged_files:
        return []

    # Extract raw factor values
    # For complexity, use cc_max (fallback to cc_avg)
    raw_complexities = [float(f.get("cc_max", f.get("cc_avg", 0))) for f in merged_files]
    raw_churns = [float(f.get("churn", 0)) for f in merged_files]
    raw_dependents = [float(f.get("in_degree", 0)) for f in merged_files]
    raw_bug_fixes = [float(f.get("bug_fix_commits", 0)) for f in merged_files]
    raw_contributors = [float(f.get("contributor_count", 0)) for f in merged_files]

    def get_min_max(vals: List[float]):
        mn = min(vals) if vals else 0.0
        mx = max(vals) if vals else 0.0
        return mn, mx

    min_comp, max_comp = get_min_max(raw_complexities)
    min_churn, max_churn = get_min_max(raw_churns)
    min_deps, max_deps = get_min_max(raw_dependents)
    min_bugs, max_bugs = get_min_max(raw_bug_fixes)
    min_contrib, max_contrib = get_min_max(raw_contributors)

    def normalize(val: float, mn: float, mx: float) -> float:
        if mx > mn:
            return (val - mn) / (mx - mn)
        return 0.0

    scored_files: List[Dict[str, Any]] = []

    for f in merged_files:
        f_copy = dict(f)

        raw_c = float(f.get("cc_max", f.get("cc_avg", 0)))
        raw_ch = float(f.get("churn", 0))
        raw_dep = float(f.get("in_degree", 0))
        raw_bug = float(f.get("bug_fix_commits", 0))
        raw_con = float(f.get("contributor_count", 0))

        norm_c = normalize(raw_c, min_comp, max_comp)
        norm_ch = normalize(raw_ch, min_churn, max_churn)
        norm_dep = normalize(raw_dep, min_deps, max_deps)
        norm_bug = normalize(raw_bug, min_bugs, max_bugs)
        norm_con = normalize(raw_con, min_contrib, max_contrib)

        # Weighted heuristic sum
        score = (
            WEIGHTS["complexity"] * norm_c
            + WEIGHTS["churn"] * norm_ch
            + WEIGHTS["dependents"] * norm_dep
            + WEIGHTS["bug_fix_commits"] * norm_bug
            + WEIGHTS["contributors"] * norm_con
        )
        score = round(score, 4)

        if score >= 0.66:
            category = "High"
        elif score >= 0.33:
            category = "Medium"
        else:
            category = "Low"

        factors = {
            "complexity": {
                "raw": raw_c,
                "normalized": round(norm_c, 4),
                "weight": WEIGHTS["complexity"],
                "impact": round(WEIGHTS["complexity"] * norm_c, 4),
            },
            "churn": {
                "raw": raw_ch,
                "normalized": round(norm_ch, 4),
                "weight": WEIGHTS["churn"],
                "impact": round(WEIGHTS["churn"] * norm_ch, 4),
            },
            "dependents": {
                "raw": raw_dep,
                "normalized": round(norm_dep, 4),
                "weight": WEIGHTS["dependents"],
                "impact": round(WEIGHTS["dependents"] * norm_dep, 4),
            },
            "bug_fix_commits": {
                "raw": raw_bug,
                "normalized": round(norm_bug, 4),
                "weight": WEIGHTS["bug_fix_commits"],
                "impact": round(WEIGHTS["bug_fix_commits"] * norm_bug, 4),
            },
            "contributors": {
                "raw": raw_con,
                "normalized": round(norm_con, 4),
                "weight": WEIGHTS["contributors"],
                "impact": round(WEIGHTS["contributors"] * norm_con, 4),
            },
        }

        # Build dynamic explanation
        # Sort factors by impact
        sorted_factors = sorted(
            factors.items(),
            key=lambda item: item[1]["impact"],
            reverse=True,
        )

        top_factors = [
            (name, data) for name, data in sorted_factors if data["normalized"] > 0.25
        ]

        if not top_factors or score < 0.20:
            explanation = "Low risk profile with minimal complexity, churn, and dependency coupling."
        else:
            factor_phrases = []
            for name, data in top_factors[:2]:
                if name == "complexity":
                    factor_phrases.append(f"high cyclomatic complexity (max CC {int(data['raw'])})")
                elif name == "churn":
                    factor_phrases.append(f"frequent code churn ({int(data['raw'])} lines modified)")
                elif name == "dependents":
                    factor_phrases.append(f"heavy dependency fan-in ({int(data['raw'])} dependent files)")
                elif name == "bug_fix_commits":
                    factor_phrases.append(f"repeated bug fixes ({int(data['raw'])} bug-fix commits)")
                elif name == "contributors":
                    factor_phrases.append(f"multiple active contributors ({int(data['raw'])} authors)")

            explanation = f"Risk driven primarily by {' and '.join(factor_phrases)}."

        f_copy["risk_score"] = score
        f_copy["risk_category"] = category
        f_copy["risk_factors"] = factors
        f_copy["explanation"] = explanation
        f_copy["model_score"] = None  # Reserved for optional ML phase model

        scored_files.append(f_copy)

    # Sort descending by risk score
    scored_files.sort(key=lambda x: x["risk_score"], reverse=True)

    if output_dir:
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "risk.json").write_text(
            json.dumps(scored_files, indent=2), encoding="utf-8"
        )

    return scored_files
