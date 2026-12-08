from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

try:
    from backend.app.codegen.models import CheckResult
    from backend.app.codegen.validators.common import run_timed_check, truncate_output
    from backend.app.gitstats import analyze_git_history
    from backend.app.graph import build_dependency_graph
    from backend.app.impact import compute_change_impact
    from backend.app.ingest import find_source_files
    from backend.app.metrics import compute_repo_metrics
    from backend.app.risk import compute_repo_risk_scores
except ImportError:
    from app.codegen.models import CheckResult
    from app.codegen.validators.common import run_timed_check, truncate_output
    from app.gitstats import analyze_git_history
    from app.graph import build_dependency_graph
    from app.impact import compute_change_impact
    from app.ingest import find_source_files
    from app.metrics import compute_repo_metrics
    from app.risk import compute_repo_risk_scores


def _edge_set(graph_data: Optional[Dict[str, Any]]) -> Set[Tuple[str, str]]:
    if not graph_data:
        return set()
    key = "edges" if "edges" in graph_data else "links"
    edges: Set[Tuple[str, str]] = set()
    for e in graph_data.get(key, []):
        s, t = e.get("source"), e.get("target")
        if s and t:
            edges.add((str(s), str(t)))
    return edges


def run_impact_risk_check(
    repo_path: Path,
    workspace: Path,
    changed_files: List[str],
    baseline_risk: Optional[List[Dict[str, Any]]] = None,
    baseline_git: Optional[List[Dict[str, Any]]] = None,
    baseline_graph: Optional[Dict[str, Any]] = None,
) -> Tuple[CheckResult, Dict[str, Any]]:
    """
    Re-run graph, impact, and risk analysis on the patched workspace for changed files.
    Reports added/removed dependency edges, new circular cycles, complexity/risk deltas,
    and blast radius without modifying core stores.
    """
    impact_delta: Dict[str, Any] = {
        "added_edges": [],
        "removed_edges": [],
        "new_cycles": [],
        "file_deltas": {},
        "blast_radius": {},
        "patched_cycles": [],
    }

    def _exec() -> CheckResult:
        # Compute baseline graph & metrics with the active parser for apples-to-apples delta,
        # reusing persisted git_stats when available.
        base_files = find_source_files(repo_path)
        base_metrics = compute_repo_metrics(repo_path, base_files)
        base_git = baseline_git or baseline_risk or analyze_git_history(repo_path, base_files)
        _, base_graph_res = build_dependency_graph(repo_path, base_files)
        base_graph = base_graph_res["graph_data"]
        bm_map = {m["file"]: m for m in base_metrics}
        bg_map = {g["file"]: g for g in base_git if "file" in g}
        bn_map = base_graph_res["node_metrics"]
        merged_base = []
        for p in base_files:
            s = p.as_posix()
            item = dict(bm_map.get(s, {}))
            item.update(bg_map.get(s, {}))
            item.update(bn_map.get(s, {}))
            merged_base.append(item)
        base_risk_list = compute_repo_risk_scores(merged_base)

        base_risk_map = {r["file"]: r for r in base_risk_list if "file" in r}
        base_git_map = bg_map

        # Patched workspace graph & risk
        after_files = find_source_files(workspace)
        after_metrics = compute_repo_metrics(workspace, after_files)
        G_after, after_graph_res = build_dependency_graph(workspace, after_files)
        after_graph = after_graph_res["graph_data"]

        am_map = {m["file"]: m for m in after_metrics}
        an_map = after_graph_res["node_metrics"]
        merged_after = []
        for p in after_files:
            s = p.as_posix()
            item = dict(am_map.get(s, {}))
            item.update(base_git_map.get(s, {}))
            item.update(an_map.get(s, {}))
            merged_after.append(item)
        after_risk_list = compute_repo_risk_scores(merged_after)
        after_risk_map = {r["file"]: r for r in after_risk_list if "file" in r}

        # Edge diff touching changed files
        changed_set = set(changed_files)
        b_edges = _edge_set(base_graph)
        a_edges = _edge_set(after_graph)
        added_edges = sorted(
            [
                {"source": s, "target": t}
                for (s, t) in (a_edges - b_edges)
                if s in changed_set or t in changed_set
            ],
            key=lambda e: (e["source"], e["target"]),
        )
        removed_edges = sorted(
            [
                {"source": s, "target": t}
                for (s, t) in (b_edges - a_edges)
                if s in changed_set or t in changed_set
            ],
            key=lambda e: (e["source"], e["target"]),
        )

        # Cycle diff
        b_cycles = {tuple(sorted(c)) for c in base_graph.get("circular_dependencies", [])}
        a_cycles_raw = after_graph.get("circular_dependencies", [])
        new_cycles = [c for c in a_cycles_raw if tuple(sorted(c)) not in b_cycles]

        # Per-file deltas and blast radius
        file_deltas: Dict[str, Dict[str, Any]] = {}
        blast_radius: Dict[str, Dict[str, Any]] = {}
        for f in changed_files:
            br = base_risk_map.get(f, {})
            ar = after_risk_map.get(f, {})
            file_deltas[f] = {
                "risk_before": br.get("risk_score"),
                "risk_after": ar.get("risk_score"),
                "risk_category_before": br.get("risk_category"),
                "risk_category_after": ar.get("risk_category"),
                "cc_max_before": br.get("cc_max"),
                "cc_max_after": ar.get("cc_max"),
                "cc_avg_before": br.get("cc_avg"),
                "cc_avg_after": ar.get("cc_avg"),
                "loc_before": br.get("loc"),
                "loc_after": ar.get("loc"),
                "in_degree_before": br.get("in_degree", 0),
                "in_degree_after": ar.get("in_degree", 0),
            }
            imp = compute_change_impact(G_after, f, max_depth=3)
            blast_radius[f] = {
                "found_in_graph": imp["found_in_graph"],
                "total_impacted": imp["total_impacted"],
                "direct_count": imp["direct_count"],
                "indirect_count": imp["indirect_count"],
                "sample_paths": [d["path_str"] for d in (imp["direct"] + imp["indirect"])[:8]],
            }

        impact_delta["added_edges"] = added_edges
        impact_delta["removed_edges"] = removed_edges
        impact_delta["new_cycles"] = new_cycles
        impact_delta["file_deltas"] = file_deltas
        impact_delta["blast_radius"] = blast_radius
        impact_delta["patched_cycles"] = a_cycles_raw

        max_blast = max((v["total_impacted"] for v in blast_radius.values()), default=0)
        summary_lines = [
            f"{f}: risk {d['risk_before']} -> {d['risk_after']} ({d['risk_category_after']}), "
            f"cc_max {d['cc_max_before']} -> {d['cc_max_after']}, "
            f"blast_radius={blast_radius[f]['total_impacted']}"
            for f, d in file_deltas.items()
        ]
        if added_edges:
            summary_lines.append(f"Added edges: {added_edges}")
        if removed_edges:
            summary_lines.append(f"Removed edges: {removed_edges}")
        if new_cycles:
            summary_lines.append(f"New circular dependencies: {new_cycles}")

        raw_out = truncate_output("\n".join(summary_lines))
        if new_cycles:
            return CheckResult(
                name="impact_risk",
                status="failed",
                summary=f"Introduced {len(new_cycles)} new circular dependency cycle(s) (max blast radius {max_blast})",
                reason="circular dependency introduced",
                raw_output_truncated=raw_out,
                files=changed_files,
                details=impact_delta,
            )

        return CheckResult(
            name="impact_risk",
            status="passed",
            summary=(
                f"Delta computed for {len(changed_files)} file(s): "
                f"+{len(added_edges)}/-{len(removed_edges)} edges, max blast radius {max_blast}"
            ),
            raw_output_truncated=raw_out,
            files=changed_files,
            details=impact_delta,
        )

    res = run_timed_check("impact_risk", changed_files, _exec)
    return res, impact_delta
