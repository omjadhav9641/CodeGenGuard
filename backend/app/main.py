import asyncio
from collections import Counter
from datetime import datetime, timezone
import os
from pathlib import Path
import subprocess
from typing import Dict, List, Any, Optional

from fastapi import FastAPI, BackgroundTasks, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

# Flexible import support whether launched from backend/ or project root
try:
    from backend.app.config import DATA_DIR, PROJECT_ROOT, get_codegen_enabled, load_project_env
    from backend.app.ingest import clone_or_locate_repo, find_python_files, find_source_files, sanitize_repo_id, normalize_repo_input
    from backend.app.metrics import compute_repo_metrics
    from backend.app.gitstats import analyze_git_history
    from backend.app.graph import build_dependency_graph
    from backend.app.risk import compute_repo_risk_scores
    from backend.app.quality import compute_repo_quality
    from backend.app.ml.predict import predict_repo_ml_risk
    from backend.app.rag.pipeline import answer_repo_question
    from backend.app.storage import get_graph_store, get_result_store
    from backend.app.storage.db_health import (
        check_neo4j_connection,
        check_postgres_connection,
        get_active_stack_info,
    )
except ImportError:
    from app.config import DATA_DIR, PROJECT_ROOT, get_codegen_enabled, load_project_env
    from app.ingest import clone_or_locate_repo, find_python_files, find_source_files, sanitize_repo_id, normalize_repo_input
    from app.metrics import compute_repo_metrics
    from app.gitstats import analyze_git_history
    from app.graph import build_dependency_graph
    from app.risk import compute_repo_risk_scores
    from app.quality import compute_repo_quality
    from app.ml.predict import predict_repo_ml_risk
    from app.rag.pipeline import answer_repo_question
    from app.storage import get_graph_store, get_result_store
    from app.storage.db_health import (
        check_neo4j_connection,
        check_postgres_connection,
        get_active_stack_info,
    )

load_project_env()
DATA_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(
    title="CodeGenGuard API",
    description="Local codebase risk-analysis and dependency impact engine",
    version="1.0.0",
)

# CORS configuration
origins = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:3001",
    "http://127.0.0.1:3001",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

if get_codegen_enabled():
    try:
        from backend.app.codegen.router import router as codegen_router
    except ImportError:
        from app.codegen.router import router as codegen_router
    app.include_router(codegen_router)


class AnalyzeRequest(BaseModel):
    repo: str


class AskRequest(BaseModel):
    question: str


def _get_result_store():
    return get_result_store(DATA_DIR)


def _get_graph_store():
    return get_graph_store(DATA_DIR)


def _read_status(repo_id: str) -> Optional[Dict[str, Any]]:
    return _get_result_store().get_status(repo_id)


def _write_status(
    repo_id: str,
    repo_input: str,
    status_str: str,
    progress: str,
    error: Optional[str] = None,
):
    _get_result_store().save_status(
        repo_id=repo_id,
        repo_input=repo_input,
        status_str=status_str,
        progress=progress,
        error=error,
    )


def _run_full_analysis(repo_input: str, repo_id: str):
    """Worker function executed in the background."""
    result_store = _get_result_store()
    graph_store = _get_graph_store()
    try:
        _write_status(repo_id, repo_input, "running", "Cloning or locating repository...")
        try:
            _, repo_path = clone_or_locate_repo(repo_input, DATA_DIR)
        except Exception as e:
            _write_status(repo_id, repo_input, "failed", "Repository clone/location failed.", error=str(e))
            return

        _write_status(repo_id, repo_input, "running", "Discovering source files...")
        py_files = find_source_files(repo_path)
        if not py_files:
            _write_status(
                repo_id,
                repo_input,
                "failed",
                "No supported source files found in repository.",
                error="No valid source files were found after applying filters.",
            )
            return

        _write_status(repo_id, repo_input, "running", f"Computing code metrics for {len(py_files)} files...")
        metrics = compute_repo_metrics(repo_path, py_files, output_dir=None)
        result_store.save_metrics(repo_id, metrics)

        _write_status(repo_id, repo_input, "running", "Analyzing Git commit history and churn...")
        git_stats = analyze_git_history(repo_path, py_files, output_dir=None)
        result_store.save_git_stats(repo_id, git_stats)

        _write_status(repo_id, repo_input, "running", "Building dependency graph and PageRank...")
        _, graph_res = build_dependency_graph(repo_path, py_files, output_dir=None)
        graph_store.save_graph(repo_id, graph_res["graph_data"])

        _write_status(repo_id, repo_input, "running", "Computing heuristic risk scores...")
        metrics_by_file = {m["file"]: m for m in metrics}
        git_by_file = {g["file"]: g for g in git_stats}
        node_metrics = graph_res.get("node_metrics", {})

        merged_files = []
        for p in py_files:
            f_str = p.as_posix()
            item = dict(metrics_by_file.get(f_str, {}))
            item.update(git_by_file.get(f_str, {}))
            item.update(node_metrics.get(f_str, {}))
            merged_files.append(item)

        risk_results = compute_repo_risk_scores(merged_files, output_dir=None)
        result_store.save_risk_results(repo_id, risk_results)

        _write_status(repo_id, repo_input, "running", "Analyzing code quality and technical debt...")
        quality_report = compute_repo_quality(
            repo_path,
            py_files,
            metrics=metrics,
            circular_dependencies=graph_res.get("circular_dependencies", []),
            repo_id=repo_id,
            output_dir=None,
        )
        result_store.save_quality_report(repo_id, quality_report)

        _write_status(repo_id, repo_input, "done", "Analysis completed successfully.")
    except Exception as e:
        _write_status(
            repo_id,
            repo_input,
            "failed",
            "An unexpected error occurred during analysis.",
            error=f"{type(e).__name__}: {str(e)}",
        )


@app.get("/health")
def health_check():
    return {
        "status": "ok",
        "service": "CodeGenGuard",
        "version": "1.0.0",
        "storage": str(DATA_DIR),
    }


@app.get("/health/databases")
def database_health_check():
    pg_res: Dict[str, Any]
    neo_res: Dict[str, Any]
    try:
        pg_res = check_postgres_connection()
    except Exception as exc:
        pg_res = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    try:
        neo_res = check_neo4j_connection()
    except Exception as exc:
        neo_res = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    return {
        "active_backends": get_active_stack_info(),
        "postgres": pg_res,
        "neo4j": neo_res,
    }


@app.post("/analyze", status_code=status.HTTP_202_ACCEPTED)
def start_analysis(payload: AnalyzeRequest, background_tasks: BackgroundTasks):
    raw_input = payload.repo.strip()
    if not raw_input:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Repository URL or local folder path cannot be empty.",
        )

    norm_input = normalize_repo_input(raw_input)
    repo_id = sanitize_repo_id(norm_input)

    # Check current status
    curr_status = _read_status(repo_id)
    if curr_status and curr_status.get("status") == "running":
        # Check if stalled (over 5 minutes without update)
        try:
            up_str = curr_status.get("updated_at")
            if up_str:
                up_dt = datetime.fromisoformat(up_str)
                age_secs = (datetime.now(timezone.utc) - up_dt).total_seconds()
                if age_secs < 300:
                    return {
                        "repo_id": repo_id,
                        "status": "running",
                        "message": f"Analysis is currently in progress: {curr_status.get('progress')}",
                    }
        except Exception:
            pass

    _write_status(repo_id, norm_input, "pending", "Analysis queued...")
    background_tasks.add_task(_run_full_analysis, norm_input, repo_id)

    return {
        "repo_id": repo_id,
        "status": "pending",
        "message": f"Analysis queued for repo '{repo_id}'. Check /repos/{repo_id}/status for progress.",
    }


@app.get("/repos")
def list_repositories():
    """List all analyzed repositories and their summary statuses."""
    return _get_result_store().list_repos()


@app.get("/repos/{id}/status")
def get_repository_status(id: str):
    st = _read_status(id)
    if not st:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Repository '{id}' not found.",
        )
    return st


@app.get("/repos/{id}/files")
def get_repository_files(id: str):
    try:
        data = _get_result_store().get_risk_results(id)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to read analysis files: {str(e)}",
        )

    if data is None:
        st = _read_status(id)
        if st and st.get("status") in ("pending", "running"):
            raise HTTPException(
                status_code=status.HTTP_202_ACCEPTED,
                detail=f"Analysis for '{id}' is still {st.get('status')}.",
            )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Analysis results for '{id}' not found. Please trigger /analyze first.",
        )
    return data


@app.get("/repos/{id}/graph")
def get_repository_graph(id: str):
    try:
        data = _get_graph_store().get_graph(id)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to read graph data: {str(e)}",
        )

    if data is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Graph data for '{id}' not found.",
        )
    return data


@app.get("/repos/{id}/impact")
def get_repository_impact(
    id: str,
    file: str = Query(..., description="Relative file path in repository"),
    depth: int = Query(3, ge=1, le=10, description="Max depth of ancestor impact traversal"),
):
    graph_store = _get_graph_store()
    try:
        graph_data = graph_store.get_graph(id)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to parse graph structure: {str(e)}",
        )

    if graph_data is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Graph data for repository '{id}' not found.",
        )

    impact_result = graph_store.get_transitive_dependents(id, file, max_depth=depth)
    _get_result_store().save_impact_result(id, file, depth, impact_result)
    return impact_result


def _resolve_existing_repo_path(repo_id: str) -> Optional[Path]:
    """Locate an already-cloned or local repository path for an analyzed repo_id."""
    cloned = DATA_DIR / "repos" / repo_id
    if cloned.is_dir():
        return cloned
    st = _read_status(repo_id)
    if st and st.get("repo_input"):
        candidate = Path(st["repo_input"])
        if candidate.is_dir():
            return candidate
    return None


@app.get("/repos/{id}/quality")
def get_repository_quality(id: str):
    result_store = _get_result_store()
    graph_store = _get_graph_store()
    try:
        existing_quality = result_store.get_quality_report(id)
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to read quality data: {str(e)}",
        )

    if existing_quality is not None:
        return existing_quality

    st = _read_status(id)
    if st and st.get("status") in ("pending", "running"):
        raise HTTPException(
            status_code=status.HTTP_202_ACCEPTED,
            detail=f"Analysis for '{id}' is still {st.get('status')}.",
        )

    # Backfill quality report on demand if repo sources + metrics/graph already exist
    metrics = result_store.get_metrics(id)
    graph_data = graph_store.get_graph(id)
    repo_path = _resolve_existing_repo_path(id)
    if repo_path and metrics is not None and graph_data is not None:
        try:
            py_files = find_source_files(repo_path)
            report = compute_repo_quality(
                repo_path,
                py_files,
                metrics=metrics,
                circular_dependencies=graph_data.get("circular_dependencies", []),
                repo_id=id,
                output_dir=None,
            )
            result_store.save_quality_report(id, report)
            return report
        except Exception as e:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Failed to compute quality indicators: {str(e)}",
            )

    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=f"Quality data for '{id}' not found. Please trigger /analyze first.",
    )


@app.get("/repos/{id}/risk-ml")
def get_repository_ml_risk(id: str):
    result_store = _get_result_store()
    model_path = DATA_DIR / "experiments" / "best_risk_model.joblib"
    if not model_path.is_file():
        return predict_repo_ml_risk(id, [], model_path)

    file_records = result_store.get_risk_results(id)
    if file_records is None:
        st = _read_status(id)
        if st and st.get("status") in ("pending", "running"):
            raise HTTPException(
                status_code=status.HTTP_202_ACCEPTED,
                detail=f"Analysis for '{id}' is still {st.get('status')}.",
            )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Analysis results for '{id}' not found. Please trigger /analyze first.",
        )

    try:
        commit_dates = [r.get("last_commit_date") for r in file_records if r.get("last_commit_date")]
        ref_date = max(commit_dates) if commit_dates else (_read_status(id) or {}).get("updated_at")
        preds = predict_repo_ml_risk(id, file_records, model_path, reference_date=ref_date)
        result_store.save_ml_predictions(id, preds)
        return preds
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to compute ML risk predictions: {str(e)}",
        )


@app.get("/ml/experiments")
def get_ml_experiments():
    try:
        data = _get_result_store().get_ml_experiments()
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to read ML experiment results: {str(e)}",
        )

    if data is None:
        return {
            "available": False,
            "message": "No ML experiment results found yet. Run the ML training pipeline first.",
        }
    data["available"] = True
    return data


@app.post("/repos/{id}/ask")
def ask_repository_assistant(id: str, payload: AskRequest):
    question = payload.question.strip()
    if not question:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Question cannot be empty.",
        )

    result_store = _get_result_store()
    graph_store = _get_graph_store()
    if result_store.get_risk_results(id) is None and graph_store.get_graph(id) is None:
        st = _read_status(id)
        if st and st.get("status") in ("pending", "running"):
            raise HTTPException(
                status_code=status.HTTP_202_ACCEPTED,
                detail=f"Analysis for '{id}' is still {st.get('status')}.",
            )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Analysis results for '{id}' not found. Please trigger /analyze first.",
        )

    repo_path = _resolve_existing_repo_path(id)
    try:
        return answer_repo_question(
            repo_id=id,
            repo_path=repo_path,
            data_dir=DATA_DIR,
            question=question,
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to answer repository question: {str(e)}",
        )


def _compute_commits_over_time(repo_path: Optional[Path], risk_data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Compute real monthly commit counts from git log (falls back to commit dates if .git absent)."""
    month_counts: Counter = Counter()
    if repo_path and (repo_path / ".git").exists():
        try:
            proc = subprocess.run(
                ["git", "log", "--format=%aI"],
                cwd=str(repo_path),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            if proc.returncode == 0:
                for line in proc.stdout.splitlines():
                    s = line.strip()
                    if len(s) >= 7:
                        month_counts[s[:7]] += 1
        except Exception:
            pass

    if not month_counts:
        for r in risk_data:
            for field in ("first_commit_date", "last_commit_date"):
                val = r.get(field)
                if isinstance(val, str) and len(val) >= 7:
                    month_counts[val[:7]] += 1

    return [{"month": m, "commits": c} for m, c in sorted(month_counts.items())]


def _detect_primary_language(risk_data: List[Dict[str, Any]]) -> str:
    counts: Counter = Counter()
    ext_map = {
        ".py": "Python",
        ".js": "JavaScript",
        ".jsx": "JavaScript",
        ".mjs": "JavaScript",
        ".cjs": "JavaScript",
        ".ts": "TypeScript",
        ".tsx": "TypeScript",
        ".java": "Java",
        ".go": "Go",
    }
    for r in risk_data:
        lang = r.get("language")
        if lang:
            label = {"python": "Python", "javascript": "JavaScript", "typescript": "TypeScript", "java": "Java", "go": "Go"}.get(str(lang).lower(), str(lang).title())
        else:
            ext = Path(str(r.get("file", ""))).suffix.lower()
            label = ext_map.get(ext, "Python")
        counts[label] += 1
    if not counts:
        return "Python"
    if len(counts) == 1:
        return next(iter(counts))
    return ", ".join(lang for lang, _ in counts.most_common(3))


@app.get("/repos/{id}/overview")
def get_repository_overview(id: str):
    risk_data = _get_result_store().get_risk_results(id)
    if risk_data is None:
        st = _read_status(id)
        if st and st.get("status") in ("pending", "running"):
            raise HTTPException(
                status_code=status.HTTP_202_ACCEPTED,
                detail=f"Analysis for '{id}' is still {st.get('status')}.",
            )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Overview data for '{id}' not found. Please trigger /analyze first.",
        )

    try:
        file_count = len(risk_data)
        total_loc = sum(int(r.get("loc", 0) or 0) for r in risk_data)
        total_functions = sum(int(r.get("num_functions", 0) or 0) for r in risk_data)
        total_classes = sum(int(r.get("num_classes", 0) or 0) for r in risk_data)
        cc_vals = [float(r.get("cc_max", 0) or 0) for r in risk_data]
        avg_cc = round(sum(cc_vals) / len(cc_vals), 2) if cc_vals else 0.0
        max_cc = int(max(cc_vals)) if cc_vals else 0

        high_count = sum(1 for r in risk_data if r.get("risk_category") == "High")
        med_count = sum(1 for r in risk_data if r.get("risk_category") == "Medium")
        low_count = sum(1 for r in risk_data if r.get("risk_category") == "Low")

        # Complexity histogram buckets
        buckets = [
            {"bucket": "0-5 (Simple)", "count": sum(1 for v in cc_vals if v <= 5)},
            {"bucket": "6-10 (Moderate)", "count": sum(1 for v in cc_vals if 5 < v <= 10)},
            {"bucket": "11-20 (Complex)", "count": sum(1 for v in cc_vals if 10 < v <= 20)},
            {"bucket": "21+ (Very High)", "count": sum(1 for v in cc_vals if v > 20)},
        ]

        repo_path = _resolve_existing_repo_path(id)
        commits_over_time = _compute_commits_over_time(repo_path, risk_data)

        return {
            "repo_id": id,
            "language": _detect_primary_language(risk_data),
            "file_count": file_count,
            "total_loc": total_loc,
            "total_functions": total_functions,
            "total_classes": total_classes,
            "avg_cc": avg_cc,
            "max_cc": max_cc,
            "risk_counts": {
                "High": high_count,
                "Medium": med_count,
                "Low": low_count,
            },
            "top_risky_files": risk_data[:5],
            "complexity_distribution": buckets,
            "commits_over_time": commits_over_time,
        }
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to build overview: {str(e)}",
        )
