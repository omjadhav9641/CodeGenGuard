import networkx as nx
from pathlib import Path
import pytest

from backend.app.graph import (
    build_repo_index,
    build_dependency_graph,
    resolve_import_target,
)
from backend.app.impact import compute_change_impact
from backend.app.risk import compute_repo_risk_scores


def test_build_dependency_graph_and_circular(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()

    # Create files:
    # a.py imports b
    # b.py imports c and a (circular!)
    # c.py imports nothing (leaf)
    (repo / "a.py").write_text("import b\nimport os\nimport requests\n", encoding="utf-8")
    (repo / "b.py").write_text("import c\nimport a\n", encoding="utf-8")
    (repo / "c.py").write_text("x = 42\n", encoding="utf-8")

    files = [Path("a.py"), Path("b.py"), Path("c.py")]
    G, results = build_dependency_graph(repo, files)

    # In G, edge A -> B means A imports B
    assert G.has_edge("a.py", "b.py")
    assert G.has_edge("b.py", "c.py")
    assert G.has_edge("b.py", "a.py")
    # os and requests should not be in the graph
    assert not G.has_node("os")
    assert not G.has_node("requests")

    # In-degree: c.py is imported by b.py (in_degree = 1)
    assert G.in_degree("c.py") == 1
    # a.py is imported by b.py (in_degree = 1)
    assert G.in_degree("a.py") == 1

    # Circular dependencies: a.py and b.py form a cycle
    circulars = results["circular_dependencies"]
    assert len(circulars) >= 1
    flat_cycle = [item for sub in circulars for item in sub]
    assert "a.py" in flat_cycle
    assert "b.py" in flat_cycle
    assert "c.py" not in flat_cycle


def test_compute_change_impact():
    # Build graph: X -> Y -> Z
    # X imports Y, Y imports Z
    # If Z changes:
    # Direct dependent: Y (depth 1, path: Y -> Z)
    # Indirect dependent: X (depth 2, path: X -> Y -> Z)
    G = nx.DiGraph()
    G.add_edge("x.py", "y.py")
    G.add_edge("y.py", "z.py")
    G.add_edge("other.py", "unrelated.py")

    impact = compute_change_impact(G, "z.py", max_depth=3)
    assert impact["found_in_graph"] is True
    assert impact["total_impacted"] == 2
    assert impact["direct_count"] == 1
    assert impact["indirect_count"] == 1

    direct_entry = impact["direct"][0]
    assert direct_entry["file"] == "y.py"
    assert direct_entry["depth"] == 1
    assert direct_entry["path"] == ["y.py", "z.py"]
    assert direct_entry["path_str"] == "y.py -> z.py"

    indirect_entry = impact["indirect"][0]
    assert indirect_entry["file"] == "x.py"
    assert indirect_entry["depth"] == 2
    assert indirect_entry["path"] == ["x.py", "y.py", "z.py"]
    assert indirect_entry["path_str"] == "x.py -> y.py -> z.py"


def test_compute_change_impact_max_depth_cutoff():
    # A -> B -> C -> D -> E
    G = nx.DiGraph()
    G.add_edge("a.py", "b.py")
    G.add_edge("b.py", "c.py")
    G.add_edge("c.py", "d.py")
    G.add_edge("d.py", "e.py")

    # If e.py changes with max_depth=2, should reach d.py (1) and c.py (2), but not b.py (3)
    impact = compute_change_impact(G, "e.py", max_depth=2)
    impacted_files = [item["file"] for item in impact["direct"] + impact["indirect"]]
    assert "d.py" in impacted_files
    assert "c.py" in impacted_files
    assert "b.py" not in impacted_files


def test_risk_score_normalization_and_categories():
    files = [
        {
            "file": "high_risk.py",
            "cc_max": 20,
            "churn": 1000,
            "in_degree": 10,
            "bug_fix_commits": 10,
            "contributor_count": 5,
        },
        {
            "file": "low_risk.py",
            "cc_max": 1,
            "churn": 10,
            "in_degree": 0,
            "bug_fix_commits": 0,
            "contributor_count": 1,
        },
    ]

    scored = compute_repo_risk_scores(files)
    assert len(scored) == 2

    high = next(f for f in scored if f["file"] == "high_risk.py")
    low = next(f for f in scored if f["file"] == "low_risk.py")

    # high_risk.py has all maximum values, so all normalized factors are 1.0 -> score = 1.0
    assert high["risk_score"] == 1.0
    assert high["risk_category"] == "High"
    assert "complexity" in high["risk_factors"]
    assert high["explanation"] is not None

    # low_risk.py has all minimum values, so all normalized factors are 0.0 -> score = 0.0
    assert low["risk_score"] == 0.0
    assert low["risk_category"] == "Low"
