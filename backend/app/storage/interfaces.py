from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional


class ResultStore(ABC):
    """Abstract storage interface for repository analysis artifacts and status."""

    @abstractmethod
    def list_repos(self) -> List[Dict[str, Any]]:
        """Return repository summary list ordered by most recently updated."""

    @abstractmethod
    def get_status(self, repo_id: str) -> Optional[Dict[str, Any]]:
        """Return current analysis status payload for repo_id, or None."""

    @abstractmethod
    def save_status(
        self,
        repo_id: str,
        repo_input: str,
        status_str: str,
        progress: str,
        error: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Persist repository analysis status."""

    @abstractmethod
    def save_metrics(self, repo_id: str, metrics: List[Dict[str, Any]]) -> None:
        """Persist per-file AST/complexity metrics."""

    @abstractmethod
    def get_metrics(self, repo_id: str) -> Optional[List[Dict[str, Any]]]:
        """Load per-file AST/complexity metrics, or None."""

    @abstractmethod
    def save_git_stats(self, repo_id: str, git_stats: List[Dict[str, Any]]) -> None:
        """Persist per-file git history analytics."""

    @abstractmethod
    def get_git_stats(self, repo_id: str) -> Optional[List[Dict[str, Any]]]:
        """Load per-file git history analytics, or None."""

    @abstractmethod
    def save_risk_results(self, repo_id: str, risk_results: List[Dict[str, Any]]) -> None:
        """Persist merged per-file heuristic risk results."""

    @abstractmethod
    def get_risk_results(self, repo_id: str) -> Optional[List[Dict[str, Any]]]:
        """Load merged per-file heuristic risk results, or None."""

    @abstractmethod
    def save_quality_report(self, repo_id: str, quality_report: Dict[str, Any]) -> None:
        """Persist code quality smells and technical debt report."""

    @abstractmethod
    def get_quality_report(self, repo_id: str) -> Optional[Dict[str, Any]]:
        """Load code quality report, or None."""

    @abstractmethod
    def save_impact_result(
        self,
        repo_id: str,
        target_file: str,
        max_depth: int,
        impact_result: Dict[str, Any],
    ) -> None:
        """Optionally persist/cache computed change-impact result."""

    @abstractmethod
    def get_impact_result(
        self,
        repo_id: str,
        target_file: str,
        max_depth: int,
    ) -> Optional[Dict[str, Any]]:
        """Retrieve cached change-impact result if stored, or None."""

    @abstractmethod
    def save_ml_experiments(self, payload: Dict[str, Any]) -> None:
        """Persist ML model comparison experiment results."""

    @abstractmethod
    def get_ml_experiments(self) -> Optional[Dict[str, Any]]:
        """Load ML experiment comparison results, or None."""

    @abstractmethod
    def save_ml_predictions(self, repo_id: str, predictions: Dict[str, Any]) -> None:
        """Persist per-file ML risk predictions for repo_id."""

    @abstractmethod
    def get_ml_predictions(self, repo_id: str) -> Optional[Dict[str, Any]]:
        """Load cached per-file ML risk predictions for repo_id, or None."""


class GraphStore(ABC):
    """Abstract interface for repository dependency graphs and impact traversal."""

    @abstractmethod
    def save_graph(
        self,
        repo_id: str,
        graph_data: Dict[str, Any],
        components: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        """Persist dependency graph nodes, edges, and optional parsed component metadata."""

    @abstractmethod
    def get_graph(self, repo_id: str) -> Optional[Dict[str, Any]]:
        """Return serialized graph payload {nodes, links, edges, circular_dependencies}."""

    @abstractmethod
    def get_direct_dependents(self, repo_id: str, target_file: str) -> List[str]:
        """Return files that directly import target_file."""

    @abstractmethod
    def get_transitive_dependents(
        self,
        repo_id: str,
        target_file: str,
        max_depth: int = 3,
    ) -> Dict[str, Any]:
        """Return change-impact payload (direct, indirect, paths, counts) up to max_depth."""

    @abstractmethod
    def get_shortest_path(
        self,
        repo_id: str,
        source_file: str,
        target_file: str,
    ) -> Optional[List[str]]:
        """Return shortest dependency path source_file -> ... -> target_file, or None."""

    @abstractmethod
    def get_circular_dependencies(self, repo_id: str) -> List[List[str]]:
        """Return circular dependency SCC file lists."""

    @abstractmethod
    def get_top_connected_files(self, repo_id: str, limit: int = 10) -> List[Dict[str, Any]]:
        """Return most connected files ordered by in_degree / pagerank."""


class VectorStore(ABC):
    """Abstract interface for RAG chunk embeddings and similarity search."""

    @abstractmethod
    def has_index(self, repo_id: str) -> bool:
        """Return True if repo_id already has indexed vector chunks."""

    @abstractmethod
    def add_chunks(self, repo_id: str, chunks: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Embed and persist chunks for repo_id. Returns manifest metadata."""

    @abstractmethod
    def similarity_search(
        self,
        repo_id: str,
        query: str,
        top_k: int = 6,
    ) -> List[Dict[str, Any]]:
        """Return top-k most similar chunks filtered by repo_id."""

    @abstractmethod
    def delete_by_repo(self, repo_id: str) -> None:
        """Delete all stored chunks/vectors for repo_id."""
