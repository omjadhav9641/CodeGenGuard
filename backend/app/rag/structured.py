import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

import networkx as nx

try:
    from backend.app.ml.predict import predict_repo_ml_risk
    from backend.app.storage import get_graph_store, get_result_store
except ImportError:
    from app.ml.predict import predict_repo_ml_risk
    from app.storage import get_graph_store, get_result_store

_GENERIC_WORDS = {
    "file",
    "files",
    "code",
    "risk",
    "risky",
    "high",
    "highest",
    "most",
    "main",
    "test",
    "tests",
    "init",
    "what",
    "which",
    "where",
    "why",
    "does",
    "depend",
    "depends",
    "import",
    "imports",
    "impact",
    "complexity",
    "churn",
    "commits",
}


def find_mentioned_files(question: str, known_files: List[str]) -> List[str]:
    """Match file paths or module names mentioned in the question against known repo files."""
    q_low = question.lower()
    # Extract explicit file-like tokens first (e.g., foo/bar.py or lib/app.js)
    py_tokens = re.findall(r"[a-zA-Z0-9_./\\-]+\.(?:py|js|jsx|mjs|cjs|ts|tsx|java|go)", q_low)
    py_tokens = [t.replace("\\", "/").lstrip("./") for t in py_tokens]

    matches: List[tuple[int, str]] = []
    for f in known_files:
        f_low = f.lower()
        base = Path(f_low).name
        stem = Path(f_low).stem

        score = 0
        if f_low in q_low:
            score = 100
        elif any(f_low == tok or f_low.endswith("/" + tok) for tok in py_tokens):
            score = 90
        elif base in q_low:
            score = 70
        elif len(stem) >= 4 and stem not in _GENERIC_WORDS and re.search(rf"\b{re.escape(stem)}\b", q_low):
            score = 40

        if score > 0:
            matches.append((score, f))

    matches.sort(key=lambda item: (-item[0], len(item[1]), item[1]))
    exact = [f for s, f in matches if s == 100]
    if exact:
        return exact[:3]
    return [f for _, f in matches[:3]]


def _load_json(path: Path) -> Any:
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def retrieve_structured_evidence(
    repo_id: str,
    data_dir: Path,
    question: str,
    question_type: str,
) -> List[Dict[str, Any]]:
    """
    Answer structured questions directly from JSON and graph artifacts
    (never from vector embeddings).
    """
    result_store = get_result_store(data_dir)
    graph_store = get_graph_store(data_dir)

    risk_data: List[Dict[str, Any]] = result_store.get_risk_results(repo_id) or []
    graph_raw = graph_store.get_graph(repo_id)
    quality_data = result_store.get_quality_report(repo_id)

    known_files = [r["file"] for r in risk_data if "file" in r]
    if not known_files and graph_raw:
        known_files = [n.get("id", "") for n in graph_raw.get("nodes", []) if n.get("id")]

    mentioned = find_mentioned_files(question, known_files)
    risk_by_file = {r["file"]: r for r in risk_data}
    evidence: List[Dict[str, Any]] = []

    if question_type == "impact" and graph_raw:
        targets = mentioned or [
            r["file"]
            for r in sorted(risk_data, key=lambda x: (-x.get("in_degree", 0), x["file"]))[:3]
            if r.get("in_degree", 0) > 0
        ]
        for tgt in targets:
            imp = graph_store.get_transitive_dependents(repo_id, tgt, max_depth=3)
            if not imp.get("found_in_graph"):
                continue
            direct_txt = ", ".join(d["path_str"] for d in imp["direct"][:10]) or "none"
            indirect_txt = ", ".join(d["path_str"] for d in imp["indirect"][:10]) or "none"
            evidence.append(
                {
                    "file": tgt,
                    "lines": "1-1",
                    "type": "impact",
                    "text": (
                        f"Change impact for {tgt} (depth<=3): "
                        f"total_impacted={imp['total_impacted']} "
                        f"(direct={imp['direct_count']}, indirect={imp['indirect_count']}). "
                        f"Direct dependent paths: {direct_txt}. "
                        f"Indirect dependent paths: {indirect_txt}."
                    ),
                }
            )
        return evidence

    if question_type == "dependency" and graph_raw:
        edges_key = "edges" if "edges" in graph_raw else "links"
        G = nx.node_link_graph(graph_raw, edges=edges_key)
        cycles = graph_store.get_circular_dependencies(repo_id)
        if "circular" in question.lower() or "cycle" in question.lower():
            if not cycles:
                evidence.append(
                    {
                        "file": known_files[0] if known_files else "graph.json",
                        "lines": "1-1",
                        "type": "graph",
                        "text": "No circular dependencies detected in the internal import graph.",
                    }
                )
            else:
                for comp in cycles[:8]:
                    evidence.append(
                        {
                            "file": comp[0],
                            "lines": "1-1",
                            "type": "graph",
                            "text": f"Circular dependency cycle ({len(comp)} files): {' <-> '.join(comp)}",
                        }
                    )
            return evidence

        targets = mentioned or [
            r["file"]
            for r in sorted(risk_data, key=lambda x: (-x.get("in_degree", 0), -x.get("pagerank", 0)))[:5]
        ]
        for tgt in targets:
            if not G.has_node(tgt):
                continue
            imports = sorted(G.successors(tgt))
            dependents = sorted(G.predecessors(tgt))
            pr = G.nodes[tgt].get("pagerank", 0.0)
            tgt_cycles = [c for c in cycles if tgt in c]
            evidence.append(
                {
                    "file": tgt,
                    "lines": "1-1",
                    "type": "graph",
                    "text": (
                        f"Graph dependencies for {tgt} (pagerank={pr}, in_degree={len(dependents)}, out_degree={len(imports)}): "
                        f"imports [{', '.join(imports[:15]) or 'none'}]; "
                        f"imported by [{', '.join(dependents[:15]) or 'none'}]; "
                        f"circular cycles: {tgt_cycles or 'none'}."
                    ),
                }
            )
        return evidence

    if question_type == "risk" and risk_data:
        targets = mentioned if mentioned else [r["file"] for r in risk_data[:7]]
        model_path = data_dir / "experiments" / "best_risk_model.joblib"
        ml_map: Dict[str, Dict[str, Any]] = {}
        if model_path.is_file():
            try:
                ml_res = predict_repo_ml_risk(repo_id, risk_data, model_path)
                ml_map = {m["file"]: m for m in ml_res.get("files", [])}
            except Exception:
                pass

        for tgt in targets:
            r = risk_by_file.get(tgt)
            if not r:
                continue
            factors = r.get("risk_factors") or {}
            factor_summary = ", ".join(
                f"{k}={v.get('raw')} (norm={v.get('normalized')}, impact={v.get('impact')})"
                for k, v in factors.items()
            )
            ml_item = ml_map.get(tgt)
            ml_txt = (
                f" ML estimate (90-day bug-fix prob)={ml_item['ml_probability']} ({ml_item['ml_category']})."
                if ml_item
                else ""
            )
            evidence.append(
                {
                    "file": tgt,
                    "lines": "1-1",
                    "type": "risk",
                    "text": (
                        f"Risk analysis for {tgt}: heuristic risk_score={r.get('risk_score')} "
                        f"({r.get('risk_category')}). Explanation: {r.get('explanation')} "
                        f"Factors: {factor_summary}.{ml_txt}"
                    ),
                }
            )
        return evidence

    if question_type == "metrics":
        q_low = question.lower()
        if any(kw in q_low for kw in ("quality", "debt", "smell")) and quality_data:
            summary = quality_data.get("summary", {})
            evidence.append(
                {
                    "file": quality_data["files"][0]["file"] if quality_data.get("files") else "quality.json",
                    "lines": "1-1",
                    "type": "quality",
                    "text": (
                        f"Repository code quality summary: total_files={summary.get('total_files')}, "
                        f"files_with_smells={summary.get('files_with_smells')}, total_smells={summary.get('total_smells')}, "
                        f"severity_counts={summary.get('severity_counts')}, avg_tech_debt_score={summary.get('avg_tech_debt_score')}, "
                        f"smell_type_counts={summary.get('smell_type_counts')}."
                    ),
                }
            )
            q_targets = (
                [f for f in quality_data.get("files", []) if f["file"] in mentioned]
                if mentioned
                else quality_data.get("files", [])[:5]
            )
            for qf in q_targets:
                top_smells = "; ".join(
                    f"[{s['severity']}] {s['type']} L{s['line']}: {s['reason']}"
                    for s in qf.get("smells", [])[:4]
                )
                evidence.append(
                    {
                        "file": qf["file"],
                        "lines": "1-1",
                        "type": "quality",
                        "text": (
                            f"Quality for {qf['file']}: tech_debt_score={qf['tech_debt_score']} "
                            f"({qf['tech_debt_level']}), smells={qf['smell_count']}, "
                            f"missing_docstring_ratio={qf['missing_docstring_ratio']}. "
                            f"Top smells: {top_smells or 'none'}."
                        ),
                    }
                )
            return evidence

        if risk_data:
            if mentioned:
                selected = [risk_by_file[t] for t in mentioned if t in risk_by_file]
            elif "loc" in q_low or "largest" in q_low or "most lines" in q_low:
                selected = sorted(risk_data, key=lambda x: (-x.get("loc", 0), x["file"]))[:6]
            else:
                selected = sorted(
                    risk_data,
                    key=lambda x: (-x.get("cc_max", 0), -x.get("cc_avg", 0), x["file"]),
                )[:6]
            total_loc = sum(int(r.get("loc", 0)) for r in risk_data)
            for idx, r in enumerate(selected):
                prefix = (
                    f"Repo totals: {len(risk_data)} Python files, {total_loc} total LOC. "
                    if idx == 0
                    else ""
                )
                evidence.append(
                    {
                        "file": r["file"],
                        "lines": "1-1",
                        "type": "metrics",
                        "text": (
                            f"{prefix}{r['file']}: loc={r.get('loc')}, cc_max={r.get('cc_max')}, "
                            f"cc_avg={r.get('cc_avg')}, num_functions={r.get('num_functions')}, "
                            f"num_classes={r.get('num_classes')}, num_imports={r.get('num_imports')}."
                        ),
                    }
                )
            return evidence

    if question_type == "git_history" and risk_data:
        q_low = question.lower()
        if mentioned:
            selected = [risk_by_file[t] for t in mentioned if t in risk_by_file]
        elif "bug" in q_low or "fix" in q_low:
            selected = sorted(
                risk_data,
                key=lambda x: (-x.get("bug_fix_commits", 0), -x.get("commit_count", 0)),
            )[:6]
        elif "contributor" in q_low or "author" in q_low:
            selected = sorted(
                risk_data,
                key=lambda x: (-x.get("contributor_count", 0), -x.get("commit_count", 0)),
            )[:6]
        elif "commit" in q_low:
            selected = sorted(
                risk_data,
                key=lambda x: (-x.get("commit_count", 0), -x.get("churn", 0)),
            )[:6]
        else:
            selected = sorted(
                risk_data,
                key=lambda x: (-x.get("churn", 0), -x.get("commit_count", 0)),
            )[:6]

        for r in selected:
            evidence.append(
                {
                    "file": r["file"],
                    "lines": "1-1",
                    "type": "git_history",
                    "text": (
                        f"Git history for {r['file']}: commit_count={r.get('commit_count')}, "
                        f"churn={r.get('churn')} (+{r.get('lines_added')}/-{r.get('lines_deleted')}), "
                        f"bug_fix_commits={r.get('bug_fix_commits')}, "
                        f"contributor_count={r.get('contributor_count')}, "
                        f"commits_last_90_days={r.get('commits_last_90_days')}, "
                        f"first_commit={r.get('first_commit_date')}, last_commit={r.get('last_commit_date')}."
                    ),
                }
            )
        return evidence

    return evidence
