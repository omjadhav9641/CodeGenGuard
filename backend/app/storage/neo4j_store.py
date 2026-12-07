import json
from typing import Any, Dict, List, Optional

from neo4j import GraphDatabase

try:
    from backend.app.config import get_neo4j_settings
    from backend.app.storage.interfaces import GraphStore
except ImportError:
    from app.config import get_neo4j_settings
    from app.storage.interfaces import GraphStore


class Neo4jGraphStore(GraphStore):
    """Neo4j-backed implementation of GraphStore using Cypher traversals."""

    def __init__(
        self,
        uri: Optional[str] = None,
        user: Optional[str] = None,
        password: Optional[str] = None,
        auto_init_schema: bool = True,
    ):
        cfg = get_neo4j_settings()
        self.uri = uri or cfg["uri"]
        self.user = user or cfg["user"]
        self.password = password or cfg["password"]
        self._driver = GraphDatabase.driver(self.uri, auth=(self.user, self.password))
        if auto_init_schema:
            self.ensure_schema()

    def close(self) -> None:
        if self._driver is not None:
            self._driver.close()

    def ensure_schema(self) -> None:
        with self._driver.session() as session:
            session.run(
                "CREATE INDEX file_repo_path_idx IF NOT EXISTS FOR (f:File) ON (f.repo_id, f.path)"
            ).consume()
            session.run(
                "CREATE INDEX repograph_id_idx IF NOT EXISTS FOR (g:RepoGraph) ON (g.repo_id)"
            ).consume()
            session.run(
                "CREATE INDEX component_repo_idx IF NOT EXISTS FOR (c:Component) ON (c.repo_id, c.file_path)"
            ).consume()

    def save_graph(
        self,
        repo_id: str,
        graph_data: Dict[str, Any],
        components: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        raw_nodes = list(graph_data.get("nodes") or [])
        raw_links = list(graph_data.get("edges") or graph_data.get("links") or [])
        cycles = list(graph_data.get("circular_dependencies") or [])

        nodes_param = []
        for n in raw_nodes:
            node_id = str(n.get("id", "")).replace("\\", "/")
            if not node_id:
                continue
            extra = {
                k: v
                for k, v in n.items()
                if k not in ("id", "in_degree", "out_degree", "pagerank")
            }
            nodes_param.append(
                {
                    "path": node_id,
                    "in_degree": int(n.get("in_degree", 0) or 0),
                    "out_degree": int(n.get("out_degree", 0) or 0),
                    "pagerank": float(n.get("pagerank", 0.0) or 0.0),
                    "extra_json": json.dumps(extra),
                }
            )

        links_param = []
        for e in raw_links:
            src = str(e.get("source", "")).replace("\\", "/")
            dst = str(e.get("target", "")).replace("\\", "/")
            if src and dst:
                extra = {k: v for k, v in e.items() if k not in ("source", "target")}
                links_param.append(
                    {"source": src, "target": dst, "extra_json": json.dumps(extra)}
                )

        comp_param = []
        if components:
            for c in components:
                comp_param.append(
                    {
                        "file_path": str(c.get("file", "")).replace("\\", "/"),
                        "name": str(c.get("name", c.get("symbol", ""))),
                        "kind": str(c.get("type", c.get("kind", "symbol"))),
                        "lines": str(c.get("lines", "1-1")),
                    }
                )

        def _tx_save(tx):
            # Clear prior graph nodes/edges for this repo cleanly
            tx.run(
                "MATCH (c:Component {repo_id: $repo_id}) DETACH DELETE c",
                repo_id=repo_id,
            ).consume()
            tx.run(
                "MATCH (f:File {repo_id: $repo_id}) DETACH DELETE f",
                repo_id=repo_id,
            ).consume()
            tx.run(
                "MATCH (g:RepoGraph {repo_id: $repo_id}) DELETE g",
                repo_id=repo_id,
            ).consume()

            tx.run(
                """
                CREATE (:RepoGraph {
                    repo_id: $repo_id,
                    directed: $directed,
                    multigraph: $multigraph,
                    circular_dependencies_json: $cycles_json
                })
                """,
                repo_id=repo_id,
                directed=bool(graph_data.get("directed", True)),
                multigraph=bool(graph_data.get("multigraph", False)),
                cycles_json=json.dumps(cycles),
            ).consume()

            if nodes_param:
                tx.run(
                    """
                    UNWIND $nodes AS n
                    CREATE (:File {
                        repo_id: $repo_id,
                        path: n.path,
                        in_degree: n.in_degree,
                        out_degree: n.out_degree,
                        pagerank: n.pagerank,
                        extra_json: n.extra_json
                    })
                    """,
                    repo_id=repo_id,
                    nodes=nodes_param,
                ).consume()

            if links_param:
                tx.run(
                    """
                    UNWIND $links AS l
                    MATCH (s:File {repo_id: $repo_id, path: l.source})
                    MATCH (t:File {repo_id: $repo_id, path: l.target})
                    CREATE (s)-[:IMPORTS {extra_json: l.extra_json}]->(t)
                    """,
                    repo_id=repo_id,
                    links=links_param,
                ).consume()

            if comp_param:
                tx.run(
                    """
                    UNWIND $components AS c
                    MATCH (f:File {repo_id: $repo_id, path: c.file_path})
                    CREATE (comp:Component {
                        repo_id: $repo_id,
                        file_path: c.file_path,
                        name: c.name,
                        kind: c.kind,
                        lines: c.lines
                    })
                    CREATE (f)-[:DEFINES]->(comp)
                    """,
                    repo_id=repo_id,
                    components=comp_param,
                ).consume()

        with self._driver.session() as session:
            session.execute_write(_tx_save)

    def get_graph(self, repo_id: str) -> Optional[Dict[str, Any]]:
        with self._driver.session() as session:
            meta = session.run(
                """
                MATCH (g:RepoGraph {repo_id: $repo_id})
                RETURN g.directed AS directed,
                       g.multigraph AS multigraph,
                       g.circular_dependencies_json AS cycles_json
                LIMIT 1
                """,
                repo_id=repo_id,
            ).single()
            if not meta:
                return None

            node_rows = session.run(
                """
                MATCH (f:File {repo_id: $repo_id})
                RETURN f.path AS id,
                       f.in_degree AS in_degree,
                       f.out_degree AS out_degree,
                       f.pagerank AS pagerank,
                       f.extra_json AS extra_json
                ORDER BY f.path ASC
                """,
                repo_id=repo_id,
            )
            nodes: List[Dict[str, Any]] = []
            for row in node_rows:
                item: Dict[str, Any] = {
                    "id": row["id"],
                    "in_degree": int(row["in_degree"] or 0),
                    "out_degree": int(row["out_degree"] or 0),
                    "pagerank": float(row["pagerank"] or 0.0),
                }
                if row["extra_json"]:
                    try:
                        extra = json.loads(row["extra_json"])
                        if isinstance(extra, dict):
                            item.update(extra)
                    except Exception:
                        pass
                nodes.append(item)

            link_rows = session.run(
                """
                MATCH (s:File {repo_id: $repo_id})-[r:IMPORTS]->(t:File {repo_id: $repo_id})
                RETURN s.path AS source, t.path AS target, r.extra_json AS extra_json
                ORDER BY source ASC, target ASC
                """,
                repo_id=repo_id,
            )
            edges: List[Dict[str, Any]] = []
            for row in link_rows:
                edge: Dict[str, Any] = {
                    "source": row["source"],
                    "target": row["target"],
                }
                if row["extra_json"]:
                    try:
                        extra = json.loads(row["extra_json"])
                        if isinstance(extra, dict):
                            edge.update(extra)
                    except Exception:
                        pass
                edges.append(edge)

        cycles = json.loads(meta["cycles_json"] or "[]")
        return {
            "directed": bool(meta["directed"]),
            "multigraph": bool(meta["multigraph"]),
            "graph": {},
            "nodes": nodes,
            "links": edges,
            "edges": [dict(e) for e in edges],
            "circular_dependencies": cycles,
        }

    def get_direct_dependents(self, repo_id: str, target_file: str) -> List[str]:
        target = target_file.replace("\\", "/")
        with self._driver.session() as session:
            rows = session.run(
                """
                MATCH (dep:File {repo_id: $repo_id})-[:IMPORTS]->(t:File {repo_id: $repo_id, path: $target})
                RETURN dep.path AS file
                ORDER BY dep.path ASC
                """,
                repo_id=repo_id,
                target=target,
            )
            return [row["file"] for row in rows]

    def get_transitive_dependents(
        self,
        repo_id: str,
        target_file: str,
        max_depth: int = 3,
    ) -> Dict[str, Any]:
        target = target_file.replace("\\", "/")
        depth_bound = max(1, min(10, int(max_depth)))

        result: Dict[str, Any] = {
            "target_file": target,
            "max_depth": depth_bound,
            "found_in_graph": False,
            "total_impacted": 0,
            "direct_count": 0,
            "indirect_count": 0,
            "direct": [],
            "indirect": [],
        }

        with self._driver.session() as session:
            exists_rec = session.run(
                """
                MATCH (t:File {repo_id: $repo_id, path: $target})
                RETURN count(t) > 0 AS found
                """,
                repo_id=repo_id,
                target=target,
            ).single()
            if not exists_rec or not exists_rec["found"]:
                return result

            result["found_in_graph"] = True
            cypher = f"""
                MATCH (t:File {{repo_id: $repo_id, path: $target}})
                MATCH (dep:File {{repo_id: $repo_id}})
                WHERE dep <> t
                MATCH p = shortestPath((dep)-[:IMPORTS*1..{depth_bound}]->(t))
                RETURN dep.path AS file,
                       length(p) AS depth,
                       [n IN nodes(p) | n.path] AS path
                ORDER BY depth ASC, file ASC
            """
            rows = session.run(cypher, repo_id=repo_id, target=target)

            direct_list: List[Dict[str, Any]] = []
            indirect_list: List[Dict[str, Any]] = []
            for row in rows:
                depth = int(row["depth"])
                path = list(row["path"])
                entry = {
                    "file": row["file"],
                    "depth": depth,
                    "path": path,
                    "path_str": " -> ".join(path),
                }
                if depth == 1:
                    direct_list.append(entry)
                else:
                    indirect_list.append(entry)

        result["direct"] = direct_list
        result["indirect"] = indirect_list
        result["direct_count"] = len(direct_list)
        result["indirect_count"] = len(indirect_list)
        result["total_impacted"] = len(direct_list) + len(indirect_list)
        return result

    def get_shortest_path(
        self,
        repo_id: str,
        source_file: str,
        target_file: str,
    ) -> Optional[List[str]]:
        src = source_file.replace("\\", "/")
        tgt = target_file.replace("\\", "/")
        if src == tgt:
            with self._driver.session() as session:
                found = session.run(
                    "MATCH (f:File {repo_id: $repo_id, path: $path}) RETURN count(f) > 0 AS ok",
                    repo_id=repo_id,
                    path=src,
                ).single()
                return [src] if found and found["ok"] else None

        with self._driver.session() as session:
            rec = session.run(
                """
                MATCH (s:File {repo_id: $repo_id, path: $src})
                MATCH (t:File {repo_id: $repo_id, path: $tgt})
                MATCH p = shortestPath((s)-[:IMPORTS*1..50]->(t))
                RETURN [n IN nodes(p) | n.path] AS path
                """,
                repo_id=repo_id,
                src=src,
                tgt=tgt,
            ).single()
        return list(rec["path"]) if rec else None

    def get_circular_dependencies(self, repo_id: str) -> List[List[str]]:
        with self._driver.session() as session:
            rec = session.run(
                """
                MATCH (g:RepoGraph {repo_id: $repo_id})
                RETURN g.circular_dependencies_json AS cycles_json
                LIMIT 1
                """,
                repo_id=repo_id,
            ).single()
        if not rec or not rec["cycles_json"]:
            return []
        return list(json.loads(rec["cycles_json"]))

    def get_top_connected_files(self, repo_id: str, limit: int = 10) -> List[Dict[str, Any]]:
        with self._driver.session() as session:
            rows = session.run(
                """
                MATCH (f:File {repo_id: $repo_id})
                RETURN f.path AS id,
                       f.in_degree AS in_degree,
                       f.out_degree AS out_degree,
                       f.pagerank AS pagerank
                ORDER BY f.in_degree DESC, f.pagerank DESC, f.path ASC
                LIMIT $limit
                """,
                repo_id=repo_id,
                limit=int(limit),
            )
            return [
                {
                    "id": row["id"],
                    "in_degree": int(row["in_degree"] or 0),
                    "out_degree": int(row["out_degree"] or 0),
                    "pagerank": float(row["pagerank"] or 0.0),
                }
                for row in rows
            ]

    def delete_repo_graph(self, repo_id: str) -> None:
        with self._driver.session() as session:
            session.run(
                "MATCH (c:Component {repo_id: $repo_id}) DETACH DELETE c",
                repo_id=repo_id,
            ).consume()
            session.run(
                "MATCH (f:File {repo_id: $repo_id}) DETACH DELETE f",
                repo_id=repo_id,
            ).consume()
            session.run(
                "MATCH (g:RepoGraph {repo_id: $repo_id}) DELETE g",
                repo_id=repo_id,
            ).consume()
