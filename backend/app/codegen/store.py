import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from backend.app.codegen.models import Proposal, utc_now_iso
except ImportError:
    from app.codegen.models import Proposal, utc_now_iso

_SAFE_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.\-]{0,127}$")


def _validate_safe_id(value: str, label: str) -> str:
    if not value or not _SAFE_ID_RE.match(value) or ".." in value:
        raise ValueError(f"Invalid {label}: {value!r}")
    return value


class CodegenStore:
    """
    Isolated JSON storage for code generation proposals and review decisions.
    Writes strictly under `<data_dir>/<repo_id>/codegen/` and never mutates
    core ResultStore, GraphStore, or VectorStore artifacts.
    """

    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)

    def repo_codegen_dir(self, repo_id: str) -> Path:
        safe_repo = _validate_safe_id(repo_id, "repo_id")
        return self.data_dir / safe_repo / "codegen"

    def proposals_dir(self, repo_id: str) -> Path:
        return self.repo_codegen_dir(repo_id) / "proposals"

    def exports_dir(self, repo_id: str) -> Path:
        return self.repo_codegen_dir(repo_id) / "exports"

    def _proposal_path(self, repo_id: str, proposal_id: str) -> Path:
        safe_pid = _validate_safe_id(proposal_id, "proposal_id")
        return self.proposals_dir(repo_id) / f"{safe_pid}.json"

    def _decisions_log_path(self, repo_id: str) -> Path:
        return self.repo_codegen_dir(repo_id) / "decisions.json"

    def save_proposal(self, proposal: Proposal) -> Proposal:
        path = self._proposal_path(proposal.repo_id, proposal.proposal_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        proposal.updated_at = utc_now_iso()
        path.write_text(proposal.model_dump_json(indent=2), encoding="utf-8")
        return proposal

    def get_proposal(self, repo_id: str, proposal_id: str) -> Optional[Proposal]:
        path = self._proposal_path(repo_id, proposal_id)
        if not path.is_file():
            return None
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            return Proposal.model_validate(raw)
        except Exception:
            return None

    def list_proposals(self, repo_id: str) -> List[Proposal]:
        pdir = self.proposals_dir(repo_id)
        if not pdir.is_dir():
            return []
        items: List[Proposal] = []
        for file_path in pdir.glob("*.json"):
            try:
                raw = json.loads(file_path.read_text(encoding="utf-8"))
                items.append(Proposal.model_validate(raw))
            except Exception:
                continue
        items.sort(key=lambda p: p.updated_at, reverse=True)
        return items

    def append_decision_log(self, repo_id: str, entry: Dict[str, Any]) -> None:
        log_path = self._decisions_log_path(repo_id)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        entries: List[Dict[str, Any]] = []
        if log_path.is_file():
            try:
                loaded = json.loads(log_path.read_text(encoding="utf-8"))
                if isinstance(loaded, list):
                    entries = loaded
            except Exception:
                entries = []
        entries.append(entry)
        log_path.write_text(json.dumps(entries, indent=2), encoding="utf-8")

    def list_decisions(self, repo_id: str) -> List[Dict[str, Any]]:
        log_path = self._decisions_log_path(repo_id)
        if not log_path.is_file():
            return []
        try:
            loaded = json.loads(log_path.read_text(encoding="utf-8"))
            return loaded if isinstance(loaded, list) else []
        except Exception:
            return []
