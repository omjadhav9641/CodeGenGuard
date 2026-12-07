import argparse
import json
from pathlib import Path
import sys
import time
from typing import Any, Dict, List

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.gitstats import analyze_git_history
from backend.app.graph import build_dependency_graph
from backend.app.ingest import find_python_files
from backend.app.metrics import compute_repo_metrics
from backend.app.ml.predict import predict_repo_ml_risk
from backend.app.quality import compute_repo_quality
from backend.app.rag.pipeline import answer_repo_question
from backend.app.rag.vectorstore import build_or_load_vector_store
from backend.app.risk import compute_repo_risk_scores


def benchmark_repo(repo_id: str, data_dir: Path = PROJECT_ROOT / "data") -> Dict[str, Any]:
    """Measure real wall-clock latencies for all CodeGenGuard stages on one cloned repo."""
    repo_path = data_dir / "repos" / repo_id
    if not repo_path.is_dir():
        raise FileNotFoundError(f"Cloned repository not found: {repo_path}")

    out_dir = data_dir / repo_id
    model_path = data_dir / "experiments" / "best_risk_model.joblib"

    # 1. Ingestion (file discovery on local cloned tree)
    t0 = time.perf_counter()
    py_files = find_python_files(repo_path)
    ingest_s = time.perf_counter() - t0

    # 2. Parsing & AST/Radon metrics
    t0 = time.perf_counter()
    metrics = compute_repo_metrics(repo_path, py_files, output_dir=None)
    parse_s = time.perf_counter() - t0

    # 3. Git history analytics
    t0 = time.perf_counter()
    git_stats = analyze_git_history(repo_path, py_files, output_dir=None)
    git_s = time.perf_counter() - t0

    # 4. Dependency graph + PageRank
    t0 = time.perf_counter()
    G, graph_res = build_dependency_graph(repo_path, py_files, output_dir=None)
    graph_s = time.perf_counter() - t0

    # Merge + heuristic risk + quality
    metrics_by_file = {m["file"]: m for m in metrics}
    git_by_file = {g["file"]: g for g in git_stats}
    node_metrics = graph_res.get("node_metrics", {})
    merged = []
    for p in py_files:
        f_str = p.as_posix()
        item = dict(metrics_by_file.get(f_str, {}))
        item.update(git_by_file.get(f_str, {}))
        item.update(node_metrics.get(f_str, {}))
        merged.append(item)

    scored = compute_repo_risk_scores(merged, output_dir=None)

    t0 = time.perf_counter()
    compute_repo_quality(
        repo_path,
        py_files,
        metrics=metrics,
        circular_dependencies=graph_res.get("circular_dependencies", []),
        repo_id=repo_id,
        output_dir=None,
    )
    quality_s = time.perf_counter() - t0

    # 5. ML inference
    t0 = time.perf_counter()
    predict_repo_ml_risk(repo_id, scored, model_path)
    ml_s = time.perf_counter() - t0

    # 6. RAG vector index build + query latency (structured + semantic)
    t0 = time.perf_counter()
    build_or_load_vector_store(repo_id, repo_path, data_dir, force_rebuild=True)
    rag_index_s = time.perf_counter() - t0

    t0 = time.perf_counter()
    answer_repo_question(repo_id, repo_path, data_dir, "Which files have the highest complexity?")
    rag_struct_s = time.perf_counter() - t0

    t0 = time.perf_counter()
    answer_repo_question(repo_id, repo_path, data_dir, "Where is core application setup or configuration handled?")
    rag_sem_s = time.perf_counter() - t0

    total_loc = sum(int(m.get("loc", 0)) for m in metrics)
    return {
        "repo_id": repo_id,
        "python_files": len(py_files),
        "total_loc": total_loc,
        "graph_edges": G.number_of_edges(),
        "ingestion_s": round(ingest_s, 3),
        "parsing_s": round(parse_s, 3),
        "git_history_s": round(git_s, 3),
        "graph_s": round(graph_s, 3),
        "quality_s": round(quality_s, 3),
        "ml_inference_s": round(ml_s, 3),
        "rag_index_s": round(rag_index_s, 3),
        "rag_structured_latency_s": round(rag_struct_s, 3),
        "rag_semantic_latency_s": round(rag_sem_s, 3),
        "rag_avg_latency_s": round((rag_struct_s + rag_sem_s) / 2.0, 3),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark pipeline performance across 3 repo sizes.")
    parser.add_argument(
        "--repos",
        nargs="+",
        default=["bottlepy_bottle", "pallets_flask", "Python-World_python-mini-projects"],
    )
    parser.add_argument("--output", default="")
    args = parser.parse_args()

    results = [benchmark_repo(r) for r in args.repos]
    print(json.dumps(results, indent=2))
    if args.output:
        out_p = Path(args.output)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(results, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
