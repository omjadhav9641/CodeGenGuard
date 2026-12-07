from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from backend.app.storage.interfaces import ResultStore
except ImportError:
    from app.storage.interfaces import ResultStore


class JsonResultStore(ResultStore):
    """JSON-backed implementation of ResultStore storing artifacts under data/<repo_id>/."""

    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)

    def _read_json(self, path: Path) -> Any:
        if not path.is_file():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return None

    def _write_json(self, path: Path, payload: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def list_repos(self) -> List[Dict[str, Any]]:
        repos: List[Dict[str, Any]] = []
        if not self.data_dir.exists():
            return repos

        for item in self.data_dir.iterdir():
            if item.is_dir() and item.name not in ("repos", "experiments"):
                s_data = self._read_json(item / "status.json")
                r_data = self._read_json(item / "risk.json")

                repo_meta: Dict[str, Any] = {
                    "id": item.name,
                    "status": s_data.get("status", "unknown") if isinstance(s_data, dict) else "unknown",
                    "progress": s_data.get("progress", "") if isinstance(s_data, dict) else "",
                    "file_count": len(r_data) if isinstance(r_data, list) else 0,
                    "high_risk_count": (
                        sum(1 for f in r_data if f.get("risk_category") == "High")
                        if isinstance(r_data, list)
                        else 0
                    ),
                    "created_at": s_data.get("created_at") if isinstance(s_data, dict) else None,
                    "updated_at": s_data.get("updated_at") if isinstance(s_data, dict) else None,
                }
                repos.append(repo_meta)

        repos.sort(key=lambda r: r.get("updated_at") or "", reverse=True)
        return repos

    def get_status(self, repo_id: str) -> Optional[Dict[str, Any]]:
        data = self._read_json(self.data_dir / repo_id / "status.json")
        return data if isinstance(data, dict) else None

    def save_status(
        self,
        repo_id: str,
        repo_input: str,
        status_str: str,
        progress: str,
        error: Optional[str] = None,
    ) -> Dict[str, Any]:
        now_iso = datetime.now(timezone.utc).isoformat()
        existing = self.get_status(repo_id) or {}
        created_at = existing.get("created_at", now_iso)
        payload = {
            "repo_id": repo_id,
            "repo_input": repo_input,
            "status": status_str,
            "progress": progress,
            "error": error,
            "created_at": created_at,
            "updated_at": now_iso,
        }
        self._write_json(self.data_dir / repo_id / "status.json", payload)
        return payload

    def save_metrics(self, repo_id: str, metrics: List[Dict[str, Any]]) -> None:
        self._write_json(self.data_dir / repo_id / "metrics.json", metrics)

    def get_metrics(self, repo_id: str) -> Optional[List[Dict[str, Any]]]:
        data = self._read_json(self.data_dir / repo_id / "metrics.json")
        return data if isinstance(data, list) else None

    def save_git_stats(self, repo_id: str, git_stats: List[Dict[str, Any]]) -> None:
        self._write_json(self.data_dir / repo_id / "git_stats.json", git_stats)

    def get_git_stats(self, repo_id: str) -> Optional[List[Dict[str, Any]]]:
        data = self._read_json(self.data_dir / repo_id / "git_stats.json")
        return data if isinstance(data, list) else None

    def save_risk_results(self, repo_id: str, risk_results: List[Dict[str, Any]]) -> None:
        self._write_json(self.data_dir / repo_id / "risk.json", risk_results)

    def get_risk_results(self, repo_id: str) -> Optional[List[Dict[str, Any]]]:
        data = self._read_json(self.data_dir / repo_id / "risk.json")
        return data if isinstance(data, list) else None

    def save_quality_report(self, repo_id: str, quality_report: Dict[str, Any]) -> None:
        self._write_json(self.data_dir / repo_id / "quality.json", quality_report)

    def get_quality_report(self, repo_id: str) -> Optional[Dict[str, Any]]:
        data = self._read_json(self.data_dir / repo_id / "quality.json")
        return data if isinstance(data, dict) else None

    def save_impact_result(
        self,
        repo_id: str,
        target_file: str,
        max_depth: int,
        impact_result: Dict[str, Any],
    ) -> None:
        impact_dir = self.data_dir / repo_id / "impact_cache"
        safe_key = f"{target_file.replace('/', '__')}_d{max_depth}.json"
        self._write_json(impact_dir / safe_key, impact_result)

    def get_impact_result(
        self,
        repo_id: str,
        target_file: str,
        max_depth: int,
    ) -> Optional[Dict[str, Any]]:
        impact_dir = self.data_dir / repo_id / "impact_cache"
        safe_key = f"{target_file.replace('/', '__')}_d{max_depth}.json"
        data = self._read_json(impact_dir / safe_key)
        return data if isinstance(data, dict) else None

    def save_ml_experiments(self, payload: Dict[str, Any]) -> None:
        self._write_json(self.data_dir / "experiments" / "results.json", payload)

    def get_ml_experiments(self) -> Optional[Dict[str, Any]]:
        data = self._read_json(self.data_dir / "experiments" / "results.json")
        return data if isinstance(data, dict) else None

    def save_ml_predictions(self, repo_id: str, predictions: Dict[str, Any]) -> None:
        self._write_json(self.data_dir / repo_id / "risk_ml.json", predictions)

    def get_ml_predictions(self, repo_id: str) -> Optional[Dict[str, Any]]:
        data = self._read_json(self.data_dir / repo_id / "risk_ml.json")
        return data if isinstance(data, dict) else None
