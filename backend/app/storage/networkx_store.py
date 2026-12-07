import json
from pathlib import Path
from typing import Any, Dict, List, Optional

import networkx as nx

try:
    from backend.app.impact import compute_change_impact
    from backend.app.storage.interfaces import GraphStore
except ImportError:
    from app.impact import compute_change_impact
    from app.storage.interfaces import GraphStore


class NetworkxGraphStore(GraphStore):
    """NetworkX + graph.json implementation of GraphStore."""

    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)

    def _graph_path(self, repo_id: str) -> Path:
        return self.data_dir / repo_id / "graph.json"

    def _load_nx_graph(self, repo_id: str) -> Optional[nx.DiGraph]:
        raw = self.get_graph(repo_id)
        if not raw:
            return None
        edges_key = "edges" if "edges" in raw else "links"
        return nx.node_link_graph(raw, edges=edges_key)

    def save_graph(
        self,
        repo_id: str,
        graph_data: Dict[str, Any],
        components: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        normalized = dict(graph_data)
        edges_list = normalized.get("edges") or normalized.get("links") or []
        normalized["links"] = edges_list
        normalized["edges"] = edges_list
        out_path = self._graph_path(repo_id)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(normalized, indent=2), encoding="utf-8")

    def get_graph(self, repo_id: str) -> Optional[Dict[str, Any]]:
        g_file = self._graph_path(repo_id)
        if not g_file.is_file():
            return None
        return json.loads(g_file.read_text(encoding="utf-8"))

    def get_direct_dependents(self, repo_id: str, target_file: str) -> List[str]:
        G = self._load_nx_graph(repo_id)
        if not G:
            return []
        target = target_file.replace("\\", "/")
        if not G.has_node(target):
            return []
        return sorted(G.predecessors(target))

    def get_transitive_dependents(
        self,
        repo_id: str,
        target_file: str,
        max_depth: int = 3,
    ) -> Dict[str, Any]:
        G = self._load_nx_graph(repo_id)
        if not G:
            return {
                "target_file": target_file.replace("\\", "/"),
                "max_depth": max_depth,
                "found_in_graph": False,
                "total_impacted": 0,
                "direct_count": 0,
                "indirect_count": 0,
                "direct": [],
                "indirect": [],
            }
        return compute_change_impact(G, target_file, max_depth=max_depth)

    def get_shortest_path(
        self,
        repo_id: str,
        source_file: str,
        target_file: str,
    ) -> Optional[List[str]]:
        G = self._load_nx_graph(repo_id)
        if not G:
            return None
        src = source_file.replace("\\", "/")
        tgt = target_file.replace("\\", "/")
        if not G.has_node(src) or not G.has_node(tgt):
            return None
        try:
            return nx.shortest_path(G, source=src, target=tgt)
        except nx.NetworkXNoPath:
            return None

    def get_circular_dependencies(self, repo_id: str) -> List[List[str]]:
        raw = self.get_graph(repo_id)
        if not raw:
            return []
        return list(raw.get("circular_dependencies") or [])

    def get_top_connected_files(self, repo_id: str, limit: int = 10) -> List[Dict[str, Any]]:
        raw = self.get_graph(repo_id)
        if not raw:
            return []
        nodes = list(raw.get("nodes") or [])
        nodes.sort(
            key=lambda n: (
                -(int(n.get("in_degree", 0) or 0)),
                -(float(n.get("pagerank", 0.0) or 0.0)),
                str(n.get("id", "")),
            )
        )
        return nodes[:limit]
