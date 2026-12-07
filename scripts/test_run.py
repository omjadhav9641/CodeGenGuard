import sys
from pathlib import Path

# Add project root to sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.app.ingest import clone_or_locate_repo, find_python_files
from backend.app.metrics import compute_repo_metrics
from backend.app.gitstats import analyze_git_history
from backend.app.graph import build_dependency_graph
from backend.app.impact import compute_change_impact
from backend.app.risk import compute_repo_risk_scores

def main():
    base_dir = Path("data")
    print("Cloning or locating repo: https://github.com/pallets/click ...")
    repo_id, repo_path = clone_or_locate_repo("https://github.com/pallets/click", base_dir)
    print(f"Repo ready: {repo_id} at {repo_path}")

    py_files = find_python_files(repo_path)
    print(f"Found {len(py_files)} Python files in repository.")

    out_dir = base_dir / repo_id
    metrics = compute_repo_metrics(repo_path, py_files, output_dir=out_dir)
    print(f"Metrics computed for {len(metrics)} files.")

    git_stats = analyze_git_history(repo_path, py_files, output_dir=out_dir)
    print(f"Git stats computed for {len(git_stats)} files.")

    G, graph_res = build_dependency_graph(repo_path, py_files, output_dir=out_dir)
    print(f"Graph built: {G.number_of_nodes()} nodes, {G.number_of_edges()} edges.")
    print(f"Circular components: {len(graph_res['circular_dependencies'])}")

    # Merge files
    metrics_by_file = {m["file"]: m for m in metrics}
    git_by_file = {g["file"]: g for g in git_stats}
    node_metrics = graph_res["node_metrics"]

    merged = []
    for p in py_files:
        f_str = p.as_posix()
        item = dict(metrics_by_file.get(f_str, {}))
        item.update(git_by_file.get(f_str, {}))
        item.update(node_metrics.get(f_str, {}))
        merged.append(item)

    risk_scored = compute_repo_risk_scores(merged, output_dir=out_dir)
    print("\n--- TOP 3 RISKY FILES ---")
    for r in risk_scored[:3]:
        print(f"File: {r['file']}")
        print(f"  Risk Score: {r['risk_score']} ({r['risk_category']})")
        print(f"  CC Max: {r.get('cc_max')}, Churn: {r.get('churn')}, Dependents: {r.get('in_degree')}, BugFixes: {r.get('bug_fix_commits')}, Contribs: {r.get('contributor_count')}")
        print(f"  Explanation: {r.get('explanation')}")

    # Test change impact on one core file
    sample_target = "src/click/core.py" if "src/click/core.py" in G else py_files[0].as_posix()
    impact = compute_change_impact(G, sample_target, max_depth=3)
    print(f"\n--- CHANGE IMPACT on '{sample_target}' ---")
    print(f"Total Impacted: {impact['total_impacted']} (Direct: {impact['direct_count']}, Indirect: {impact['indirect_count']})")
    if impact["direct"]:
        print(f"Direct Dependent Sample: {impact['direct'][0]['path_str']}")
    if impact["indirect"]:
        print(f"Indirect Dependent Sample: {impact['indirect'][0]['path_str']}")

if __name__ == "__main__":
    main()
