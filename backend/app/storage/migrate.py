from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from backend.app.config import DATA_DIR
    from backend.app.storage.json_store import JsonResultStore
    from backend.app.storage.neo4j_store import Neo4jGraphStore
    from backend.app.storage.networkx_store import NetworkxGraphStore
    from backend.app.storage.postgres_store import PostgresResultStore
except ImportError:
    from app.config import DATA_DIR
    from app.storage.json_store import JsonResultStore
    from app.storage.neo4j_store import Neo4jGraphStore
    from app.storage.networkx_store import NetworkxGraphStore
    from app.storage.postgres_store import PostgresResultStore


def migrate_json_to_postgres(
    data_dir: Optional[Path] = None,
    dsn: Optional[str] = None,
) -> Dict[str, Any]:
    """Idempotently migrate existing JSON artifacts from data/ into PostgreSQL."""
    src_dir = Path(data_dir) if data_dir is not None else DATA_DIR
    src = JsonResultStore(src_dir)
    dst = PostgresResultStore(dsn=dsn)

    migrated_repos: List[str] = []
    skipped_repos: List[str] = []

    for repo_meta in src.list_repos():
        repo_id = repo_meta["id"]
        st = src.get_status(repo_id)
        if st:
            dst.save_status(
                repo_id=repo_id,
                repo_input=st.get("repo_input", repo_id),
                status_str=st.get("status", "unknown"),
                progress=st.get("progress", ""),
                error=st.get("error"),
                created_at=st.get("created_at"),
                updated_at=st.get("updated_at"),
            )
        else:
            skipped_repos.append(repo_id)
            continue

        metrics = src.get_metrics(repo_id)
        if metrics is not None:
            dst.save_metrics(repo_id, metrics)

        git_stats = src.get_git_stats(repo_id)
        if git_stats is not None:
            dst.save_git_stats(repo_id, git_stats)

        risk_results = src.get_risk_results(repo_id)
        if risk_results is not None:
            dst.save_risk_results(repo_id, risk_results)

        quality_report = src.get_quality_report(repo_id)
        if quality_report is not None:
            dst.save_quality_report(repo_id, quality_report)

        ml_preds = src.get_ml_predictions(repo_id)
        if ml_preds is not None:
            dst.save_ml_predictions(repo_id, ml_preds)

        migrated_repos.append(repo_id)

    experiments = src.get_ml_experiments()
    experiments_migrated = False
    if experiments is not None:
        dst.save_ml_experiments(experiments)
        experiments_migrated = True

    return {
        "migrated_repos": migrated_repos,
        "skipped_repos": skipped_repos,
        "repo_count": len(migrated_repos),
        "experiments_migrated": experiments_migrated,
    }


def migrate_json_graphs_to_neo4j(
    data_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Idempotently migrate existing graph.json files from data/ into Neo4j."""
    src_dir = Path(data_dir) if data_dir is not None else DATA_DIR
    nx_store = NetworkxGraphStore(src_dir)
    neo_store = Neo4jGraphStore()
    migrated: List[str] = []

    try:
        if src_dir.exists():
            for item in sorted(src_dir.iterdir()):
                if item.is_dir() and item.name not in ("repos", "experiments"):
                    g_data = nx_store.get_graph(item.name)
                    if g_data is not None:
                        neo_store.save_graph(item.name, g_data)
                        migrated.append(item.name)
    finally:
        neo_store.close()

    return {
        "migrated_graphs": migrated,
        "graph_count": len(migrated),
    }


if __name__ == "__main__":
    pg_summary = migrate_json_to_postgres()
    neo_summary = migrate_json_graphs_to_neo4j()
    print(f"PostgreSQL migration complete: {pg_summary}")
    print(f"Neo4j graph migration complete: {neo_summary}")
