import argparse
import json
from pathlib import Path
import subprocess
import sys
from typing import Any, Dict, List, Optional

import networkx as nx

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.gitstats import resolve_git_rename
from backend.app.impact import compute_change_impact


def _collect_cochange_commits(
    repo_path: Path,
    valid_files: set[str],
    max_commits: int = 500,
    min_files: int = 2,
    max_files: int = 15,
) -> List[Dict[str, Any]]:
    """Extract historical commits modifying 2..max_files tracked Python files."""
    proc = subprocess.run(
        ["git", "log", "--no-merges", f"-n{max_commits}", "--name-only", "--format=COMMIT:%H"],
        cwd=str(repo_path),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git log failed in {repo_path}: {proc.stderr.strip()}")

    commits: List[Dict[str, Any]] = []
    cur_hash: Optional[str] = None
    cur_files: set[str] = set()

    def _flush() -> None:
        if cur_hash and min_files <= len(cur_files) <= max_files:
            commits.append({"hash": cur_hash, "files": sorted(cur_files)})

    for raw in proc.stdout.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("COMMIT:"):
            _flush()
            cur_hash = line[len("COMMIT:") :]
            cur_files = set()
            continue
        resolved = resolve_git_rename(line).replace("\\", "/")
        if resolved in valid_files:
            cur_files.add(resolved)
    _flush()
    return commits


def evaluate_repo_impact(
    repo_id: str,
    data_dir: Path = PROJECT_ROOT / "data",
    max_commits: int = 500,
    max_depth: int = 3,
    top_k_list: tuple[int, ...] = (5, 10),
) -> Dict[str, Any]:
    """
    Evaluate graph-based change-impact prediction against historical co-change commits.
    For each multi-file commit and each changed file f, checks whether the other files
    in that commit appear in compute_change_impact(G, f, max_depth=max_depth).
    """
    graph_file = data_dir / repo_id / "graph.json"
    repo_path = data_dir / "repos" / repo_id
    if not graph_file.is_file():
        raise FileNotFoundError(f"graph.json not found for '{repo_id}' at {graph_file}")
    if not (repo_path / ".git").exists():
        raise FileNotFoundError(f"Git repo not found for '{repo_id}' at {repo_path}")

    raw_graph = json.loads(graph_file.read_text(encoding="utf-8"))
    G = nx.node_link_graph(raw_graph)
    valid_files = set(G.nodes())

    commits = _collect_cochange_commits(repo_path, valid_files, max_commits=max_commits)
    if not commits:
        return {
            "repo_id": repo_id,
            "commits_evaluated": 0,
            "queries_evaluated": 0,
            "mean_precision": 0.0,
            "mean_recall": 0.0,
            "hit_rate_any": 0.0,
            **{f"hit_rate_at_{k}": 0.0 for k in top_k_list},
        }

    precisions: List[float] = []
    recalls: List[float] = []
    any_hits = 0
    topk_hits = {k: 0 for k in top_k_list}
    queries = 0

    for commit in commits:
        changed = commit["files"]
        for seed in changed:
            actual_peers = set(changed) - {seed}
            if not actual_peers:
                continue
            queries += 1

            impact = compute_change_impact(G, seed, max_depth=max_depth)
            ordered_preds = [
                item["file"] for item in (impact["direct"] + impact["indirect"])
            ]
            pred_set = set(ordered_preds)
            overlap = pred_set & actual_peers

            prec = len(overlap) / len(pred_set) if pred_set else 0.0
            rec = len(overlap) / len(actual_peers)
            precisions.append(prec)
            recalls.append(rec)

            if overlap:
                any_hits += 1
            for k in top_k_list:
                if set(ordered_preds[:k]) & actual_peers:
                    topk_hits[k] += 1

    result: Dict[str, Any] = {
        "repo_id": repo_id,
        "max_depth": max_depth,
        "commits_evaluated": len(commits),
        "queries_evaluated": queries,
        "mean_precision": round(sum(precisions) / queries, 4) if queries else 0.0,
        "mean_recall": round(sum(recalls) / queries, 4) if queries else 0.0,
        "hit_rate_any": round(any_hits / queries, 4) if queries else 0.0,
    }
    for k in top_k_list:
        result[f"hit_rate_at_{k}"] = round(topk_hits[k] / queries, 4) if queries else 0.0
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate change-impact precision, recall, and top-K hit rate.")
    parser.add_argument(
        "--repos",
        nargs="+",
        default=["pallets_click", "pallets_flask", "psf_requests"],
        help="Repository IDs under data/ to evaluate.",
    )
    parser.add_argument("--max-commits", type=int, default=500)
    parser.add_argument("--max-depth", type=int, default=3)
    parser.add_argument("--output", type=str, default="")
    args = parser.parse_args()

    reports = [
        evaluate_repo_impact(
            repo_id=r,
            max_commits=args.max_commits,
            max_depth=args.max_depth,
        )
        for r in args.repos
    ]
    print(json.dumps(reports, indent=2))
    if args.output:
        out_p = Path(args.output)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(reports, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
