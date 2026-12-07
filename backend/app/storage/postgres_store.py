from datetime import datetime, timezone
import json
from typing import Any, Dict, List, Optional

import psycopg
from psycopg.rows import dict_row

try:
    from backend.app.config import get_postgres_dsn
    from backend.app.storage.interfaces import ResultStore
except ImportError:
    from app.config import get_postgres_dsn
    from app.storage.interfaces import ResultStore


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS repositories (
    repo_id TEXT PRIMARY KEY,
    repo_input TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'unknown',
    progress TEXT NOT NULL DEFAULT '',
    error TEXT,
    has_metrics BOOLEAN NOT NULL DEFAULT FALSE,
    has_git_stats BOOLEAN NOT NULL DEFAULT FALSE,
    has_risk BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS file_metrics (
    repo_id TEXT NOT NULL REFERENCES repositories(repo_id) ON DELETE CASCADE,
    file_path TEXT NOT NULL,
    loc INTEGER NOT NULL DEFAULT 0,
    cc_avg DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    cc_max INTEGER NOT NULL DEFAULT 0,
    num_functions INTEGER NOT NULL DEFAULT 0,
    num_classes INTEGER NOT NULL DEFAULT 0,
    num_imports INTEGER NOT NULL DEFAULT 0,
    payload JSONB NOT NULL,
    PRIMARY KEY (repo_id, file_path)
);

CREATE TABLE IF NOT EXISTS git_stats (
    repo_id TEXT NOT NULL REFERENCES repositories(repo_id) ON DELETE CASCADE,
    file_path TEXT NOT NULL,
    commit_count INTEGER NOT NULL DEFAULT 0,
    churn INTEGER NOT NULL DEFAULT 0,
    bug_fix_commits INTEGER NOT NULL DEFAULT 0,
    contributor_count INTEGER NOT NULL DEFAULT 0,
    payload JSONB NOT NULL,
    PRIMARY KEY (repo_id, file_path)
);

CREATE TABLE IF NOT EXISTS risk_scores (
    repo_id TEXT NOT NULL REFERENCES repositories(repo_id) ON DELETE CASCADE,
    file_path TEXT NOT NULL,
    risk_score DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    risk_category TEXT NOT NULL DEFAULT 'Low',
    payload JSONB NOT NULL,
    PRIMARY KEY (repo_id, file_path)
);

CREATE INDEX IF NOT EXISTS idx_risk_scores_repo_score
    ON risk_scores (repo_id, risk_score DESC);

CREATE TABLE IF NOT EXISTS quality_reports (
    repo_id TEXT PRIMARY KEY REFERENCES repositories(repo_id) ON DELETE CASCADE,
    total_files INTEGER NOT NULL DEFAULT 0,
    files_with_smells INTEGER NOT NULL DEFAULT 0,
    total_smells INTEGER NOT NULL DEFAULT 0,
    avg_tech_debt_score DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    payload JSONB NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS impact_results (
    repo_id TEXT NOT NULL REFERENCES repositories(repo_id) ON DELETE CASCADE,
    target_file TEXT NOT NULL,
    max_depth INTEGER NOT NULL,
    total_impacted INTEGER NOT NULL DEFAULT 0,
    payload JSONB NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (repo_id, target_file, max_depth)
);

CREATE TABLE IF NOT EXISTS ml_experiments (
    id INTEGER PRIMARY KEY,
    best_model_name TEXT,
    payload JSONB NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS ml_predictions (
    repo_id TEXT PRIMARY KEY REFERENCES repositories(repo_id) ON DELETE CASCADE,
    available BOOLEAN NOT NULL DEFAULT FALSE,
    payload JSONB NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
"""


def _iso_utc(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def _parse_dt(val: Optional[str]) -> Optional[datetime]:
    if not val:
        return None
    try:
        dt = datetime.fromisoformat(val)
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


class PostgresResultStore(ResultStore):
    """PostgreSQL-backed implementation of ResultStore."""

    def __init__(self, dsn: Optional[str] = None, auto_init_schema: bool = True):
        self.dsn = dsn or get_postgres_dsn()
        if auto_init_schema:
            self.ensure_schema()

    def _connect(self) -> psycopg.Connection:
        return psycopg.connect(self.dsn, row_factory=dict_row)

    def ensure_schema(self) -> None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(SCHEMA_SQL)
            conn.commit()

    def _ensure_repo_row(self, cur: psycopg.Cursor, repo_id: str) -> None:
        cur.execute(
            """
            INSERT INTO repositories (repo_id)
            VALUES (%s)
            ON CONFLICT (repo_id) DO NOTHING
            """,
            (repo_id,),
        )

    def list_repos(self) -> List[Dict[str, Any]]:
        sql = """
            SELECT
                r.repo_id,
                r.status,
                r.progress,
                r.created_at,
                r.updated_at,
                COALESCE(COUNT(rs.file_path), 0) AS file_count,
                COALESCE(SUM(CASE WHEN rs.risk_category = 'High' THEN 1 ELSE 0 END), 0) AS high_risk_count
            FROM repositories r
            LEFT JOIN risk_scores rs ON rs.repo_id = r.repo_id
            GROUP BY r.repo_id, r.status, r.progress, r.created_at, r.updated_at
            ORDER BY r.updated_at DESC
        """
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql)
                rows = cur.fetchall()

        return [
            {
                "id": row["repo_id"],
                "status": row["status"],
                "progress": row["progress"] or "",
                "file_count": int(row["file_count"] or 0),
                "high_risk_count": int(row["high_risk_count"] or 0),
                "created_at": _iso_utc(row["created_at"]),
                "updated_at": _iso_utc(row["updated_at"]),
            }
            for row in rows
        ]

    def get_status(self, repo_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT repo_id, repo_input, status, progress, error, created_at, updated_at
                    FROM repositories
                    WHERE repo_id = %s
                    """,
                    (repo_id,),
                )
                row = cur.fetchone()
        if not row:
            return None
        return {
            "repo_id": row["repo_id"],
            "repo_input": row["repo_input"],
            "status": row["status"],
            "progress": row["progress"] or "",
            "error": row["error"],
            "created_at": _iso_utc(row["created_at"]),
            "updated_at": _iso_utc(row["updated_at"]),
        }

    def save_status(
        self,
        repo_id: str,
        repo_input: str,
        status_str: str,
        progress: str,
        error: Optional[str] = None,
        created_at: Optional[str] = None,
        updated_at: Optional[str] = None,
    ) -> Dict[str, Any]:
        now_dt = datetime.now(timezone.utc)
        c_dt = _parse_dt(created_at) or now_dt
        u_dt = _parse_dt(updated_at) or now_dt

        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO repositories (
                        repo_id, repo_input, status, progress, error, created_at, updated_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (repo_id) DO UPDATE SET
                        repo_input = EXCLUDED.repo_input,
                        status = EXCLUDED.status,
                        progress = EXCLUDED.progress,
                        error = EXCLUDED.error,
                        created_at = CASE
                            WHEN %s::text IS NOT NULL THEN EXCLUDED.created_at
                            ELSE repositories.created_at
                        END,
                        updated_at = EXCLUDED.updated_at
                    RETURNING created_at, updated_at
                    """,
                    (repo_id, repo_input, status_str, progress, error, c_dt, u_dt, created_at),
                )
                ts_row = cur.fetchone()
            conn.commit()

        return {
            "repo_id": repo_id,
            "repo_input": repo_input,
            "status": status_str,
            "progress": progress,
            "error": error,
            "created_at": _iso_utc(ts_row["created_at"]),
            "updated_at": _iso_utc(ts_row["updated_at"]),
        }

    def save_metrics(self, repo_id: str, metrics: List[Dict[str, Any]]) -> None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                self._ensure_repo_row(cur, repo_id)
                cur.execute("DELETE FROM file_metrics WHERE repo_id = %s", (repo_id,))
                if metrics:
                    rows = [
                        (
                            repo_id,
                            item.get("file", ""),
                            int(item.get("loc", 0) or 0),
                            float(item.get("cc_avg", 0.0) or 0.0),
                            int(item.get("cc_max", 0) or 0),
                            int(item.get("num_functions", 0) or 0),
                            int(item.get("num_classes", 0) or 0),
                            int(item.get("num_imports", 0) or 0),
                            json.dumps(item),
                        )
                        for item in metrics
                    ]
                    cur.executemany(
                        """
                        INSERT INTO file_metrics (
                            repo_id, file_path, loc, cc_avg, cc_max,
                            num_functions, num_classes, num_imports, payload
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                        """,
                        rows,
                    )
                cur.execute(
                    "UPDATE repositories SET has_metrics = TRUE WHERE repo_id = %s",
                    (repo_id,),
                )
            conn.commit()

    def get_metrics(self, repo_id: str) -> Optional[List[Dict[str, Any]]]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT has_metrics FROM repositories WHERE repo_id = %s",
                    (repo_id,),
                )
                repo_row = cur.fetchone()
                if not repo_row or not repo_row["has_metrics"]:
                    return None
                cur.execute(
                    """
                    SELECT payload
                    FROM file_metrics
                    WHERE repo_id = %s
                    ORDER BY file_path ASC
                    """,
                    (repo_id,),
                )
                return [row["payload"] for row in cur.fetchall()]

    def save_git_stats(self, repo_id: str, git_stats: List[Dict[str, Any]]) -> None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                self._ensure_repo_row(cur, repo_id)
                cur.execute("DELETE FROM git_stats WHERE repo_id = %s", (repo_id,))
                if git_stats:
                    rows = [
                        (
                            repo_id,
                            item.get("file", ""),
                            int(item.get("commit_count", 0) or 0),
                            int(item.get("churn", 0) or 0),
                            int(item.get("bug_fix_commits", 0) or 0),
                            int(item.get("contributor_count", 0) or 0),
                            json.dumps(item),
                        )
                        for item in git_stats
                    ]
                    cur.executemany(
                        """
                        INSERT INTO git_stats (
                            repo_id, file_path, commit_count, churn,
                            bug_fix_commits, contributor_count, payload
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb)
                        """,
                        rows,
                    )
                cur.execute(
                    "UPDATE repositories SET has_git_stats = TRUE WHERE repo_id = %s",
                    (repo_id,),
                )
            conn.commit()

    def get_git_stats(self, repo_id: str) -> Optional[List[Dict[str, Any]]]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT has_git_stats FROM repositories WHERE repo_id = %s",
                    (repo_id,),
                )
                repo_row = cur.fetchone()
                if not repo_row or not repo_row["has_git_stats"]:
                    return None
                cur.execute(
                    """
                    SELECT payload
                    FROM git_stats
                    WHERE repo_id = %s
                    ORDER BY file_path ASC
                    """,
                    (repo_id,),
                )
                return [row["payload"] for row in cur.fetchall()]

    def save_risk_results(self, repo_id: str, risk_results: List[Dict[str, Any]]) -> None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                self._ensure_repo_row(cur, repo_id)
                cur.execute("DELETE FROM risk_scores WHERE repo_id = %s", (repo_id,))
                if risk_results:
                    rows = [
                        (
                            repo_id,
                            item.get("file", ""),
                            float(item.get("risk_score", 0.0) or 0.0),
                            str(item.get("risk_category", "Low")),
                            json.dumps(item),
                        )
                        for item in risk_results
                    ]
                    cur.executemany(
                        """
                        INSERT INTO risk_scores (
                            repo_id, file_path, risk_score, risk_category, payload
                        )
                        VALUES (%s, %s, %s, %s, %s::jsonb)
                        """,
                        rows,
                    )
                cur.execute(
                    "UPDATE repositories SET has_risk = TRUE WHERE repo_id = %s",
                    (repo_id,),
                )
            conn.commit()

    def get_risk_results(self, repo_id: str) -> Optional[List[Dict[str, Any]]]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT has_risk FROM repositories WHERE repo_id = %s",
                    (repo_id,),
                )
                repo_row = cur.fetchone()
                if not repo_row or not repo_row["has_risk"]:
                    return None
                cur.execute(
                    """
                    SELECT payload
                    FROM risk_scores
                    WHERE repo_id = %s
                    ORDER BY risk_score DESC, file_path ASC
                    """,
                    (repo_id,),
                )
                return [row["payload"] for row in cur.fetchall()]

    def save_quality_report(self, repo_id: str, quality_report: Dict[str, Any]) -> None:
        summary = quality_report.get("summary") or {}
        with self._connect() as conn:
            with conn.cursor() as cur:
                self._ensure_repo_row(cur, repo_id)
                cur.execute(
                    """
                    INSERT INTO quality_reports (
                        repo_id, total_files, files_with_smells,
                        total_smells, avg_tech_debt_score, payload, updated_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s::jsonb, NOW())
                    ON CONFLICT (repo_id) DO UPDATE SET
                        total_files = EXCLUDED.total_files,
                        files_with_smells = EXCLUDED.files_with_smells,
                        total_smells = EXCLUDED.total_smells,
                        avg_tech_debt_score = EXCLUDED.avg_tech_debt_score,
                        payload = EXCLUDED.payload,
                        updated_at = NOW()
                    """,
                    (
                        repo_id,
                        int(summary.get("total_files", 0) or 0),
                        int(summary.get("files_with_smells", 0) or 0),
                        int(summary.get("total_smells", 0) or 0),
                        float(summary.get("avg_tech_debt_score", 0.0) or 0.0),
                        json.dumps(quality_report),
                    ),
                )
            conn.commit()

    def get_quality_report(self, repo_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT payload FROM quality_reports WHERE repo_id = %s",
                    (repo_id,),
                )
                row = cur.fetchone()
        return row["payload"] if row else None

    def save_impact_result(
        self,
        repo_id: str,
        target_file: str,
        max_depth: int,
        impact_result: Dict[str, Any],
    ) -> None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                self._ensure_repo_row(cur, repo_id)
                cur.execute(
                    """
                    INSERT INTO impact_results (
                        repo_id, target_file, max_depth, total_impacted, payload, updated_at
                    )
                    VALUES (%s, %s, %s, %s, %s::jsonb, NOW())
                    ON CONFLICT (repo_id, target_file, max_depth) DO UPDATE SET
                        total_impacted = EXCLUDED.total_impacted,
                        payload = EXCLUDED.payload,
                        updated_at = NOW()
                    """,
                    (
                        repo_id,
                        target_file,
                        int(max_depth),
                        int(impact_result.get("total_impacted", 0) or 0),
                        json.dumps(impact_result),
                    ),
                )
            conn.commit()

    def get_impact_result(
        self,
        repo_id: str,
        target_file: str,
        max_depth: int,
    ) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT payload
                    FROM impact_results
                    WHERE repo_id = %s AND target_file = %s AND max_depth = %s
                    """,
                    (repo_id, target_file, int(max_depth)),
                )
                row = cur.fetchone()
        return row["payload"] if row else None

    def save_ml_experiments(self, payload: Dict[str, Any]) -> None:
        best = payload.get("best_model")
        best_name = best.get("model_name") if isinstance(best, dict) else (str(best) if best else None)
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO ml_experiments (id, best_model_name, payload, updated_at)
                    VALUES (1, %s, %s::jsonb, NOW())
                    ON CONFLICT (id) DO UPDATE SET
                        best_model_name = EXCLUDED.best_model_name,
                        payload = EXCLUDED.payload,
                        updated_at = NOW()
                    """,
                    (best_name, json.dumps(payload)),
                )
            conn.commit()

    def get_ml_experiments(self) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT payload FROM ml_experiments WHERE id = 1")
                row = cur.fetchone()
        return row["payload"] if row else None

    def save_ml_predictions(self, repo_id: str, predictions: Dict[str, Any]) -> None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                self._ensure_repo_row(cur, repo_id)
                cur.execute(
                    """
                    INSERT INTO ml_predictions (repo_id, available, payload, updated_at)
                    VALUES (%s, %s, %s::jsonb, NOW())
                    ON CONFLICT (repo_id) DO UPDATE SET
                        available = EXCLUDED.available,
                        payload = EXCLUDED.payload,
                        updated_at = NOW()
                    """,
                    (repo_id, bool(predictions.get("available", False)), json.dumps(predictions)),
                )
            conn.commit()

    def get_ml_predictions(self, repo_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT payload FROM ml_predictions WHERE repo_id = %s",
                    (repo_id,),
                )
                row = cur.fetchone()
        return row["payload"] if row else None

    def delete_repo(self, repo_id: str) -> None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM repositories WHERE repo_id = %s", (repo_id,))
            conn.commit()
