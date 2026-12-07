import ast
import json
import posixpath
from pathlib import Path
from typing import Dict, List, Set, Tuple, Any, Optional

import networkx as nx

try:
    from backend.app.config import get_parser_backend
    from backend.app.parsers import get_parser
except ImportError:
    from app.config import get_parser_backend
    from app.parsers import get_parser

_JS_TS_EXTS = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx")


def build_repo_index(python_files: List[Path]) -> Dict[str, str]:
    """
    Build lookup mappings for multi-language import resolution.
    Maps dotted module representations, extensionless relative paths, index files,
    Java package classes, and canonical paths to canonical relative file paths.
    """
    index: Dict[str, str] = {}

    for p in python_files:
        canonical = p.as_posix()
        index[canonical] = canonical

        low = canonical.lower()
        if low.endswith(".py"):
            base = canonical[:-3]
            dot_path = base.replace("/", ".")
            index[dot_path] = canonical
            if base.endswith("/__init__"):
                pkg_dot = base[:-9].replace("/", ".")
                index[pkg_dot] = canonical
            if dot_path.startswith("src."):
                stripped = dot_path[4:]
                index[stripped] = canonical
                if stripped.endswith(".__init__"):
                    index[stripped[:-9]] = canonical
        elif low.endswith(_JS_TS_EXTS):
            stem = canonical.rsplit(".", 1)[0]
            index.setdefault(stem, canonical)
            if stem.endswith("/index"):
                pkg_dir = stem[:-6]
                if pkg_dir:
                    index.setdefault(pkg_dir, canonical)
        elif low.endswith(".java"):
            dot_java = canonical[:-5].replace("/", ".")
            index.setdefault(dot_java, canonical)
        elif low.endswith(".go") and not low.endswith("_test.go"):
            parent_dir = Path(canonical).parent.as_posix()
            if parent_dir != ".":
                index.setdefault(f"go_pkg:{parent_dir}", canonical)

    return index


def resolve_import_target(
    current_file: str,
    node: ast.AST,
    repo_index: Dict[str, str],
) -> List[str]:
    """
    Resolve ast.Import or ast.ImportFrom to canonical repo file paths.
    Returns empty list if import is external or stdlib.
    """
    targets: Set[str] = set()
    current_dir = Path(current_file).parent.as_posix()
    if current_dir == ".":
        current_dir = ""

    if isinstance(node, ast.Import):
        for alias in node.names:
            mod_name = alias.name
            # Check direct match in repo index
            if mod_name in repo_index:
                targets.add(repo_index[mod_name])
            else:
                # Try relative to current directory
                curr_dot = f"{current_dir.replace('/', '.')}.{mod_name}".strip(".")
                if curr_dot in repo_index:
                    targets.add(repo_index[curr_dot])

    elif isinstance(node, ast.ImportFrom):
        level = node.level or 0
        module = node.module or ""

        if level > 0:
            # Relative import
            # level=1: current directory
            # level=2: parent directory, etc.
            curr_parts = current_dir.split("/") if current_dir else []
            # Pop (level - 1) parts
            pop_count = level - 1
            if pop_count <= len(curr_parts):
                target_base_parts = curr_parts[: len(curr_parts) - pop_count] if pop_count > 0 else curr_parts
                if module:
                    target_base_parts.extend(module.split("."))

                base_dot = ".".join(p for p in target_base_parts if p)

                # Check if base_dot itself is a module file
                if base_dot in repo_index:
                    targets.add(repo_index[base_dot])

                # Also check if any imported name is a submodule file inside base_dot
                for alias in node.names:
                    cand_dot = f"{base_dot}.{alias.name}".strip(".")
                    if cand_dot in repo_index:
                        targets.add(repo_index[cand_dot])
        else:
            # Absolute import from repo
            if module in repo_index:
                targets.add(repo_index[module])

            # Or submodule in imported names: from click import core
            for alias in node.names:
                cand_dot = f"{module}.{alias.name}".strip(".") if module else alias.name
                if cand_dot in repo_index:
                    targets.add(repo_index[cand_dot])

            # Also check if module was imported relative to current directory
            if current_dir:
                curr_dot = f"{current_dir.replace('/', '.')}.{module}".strip(".")
                if curr_dot in repo_index:
                    targets.add(repo_index[curr_dot])

    return list(targets)


def _resolve_structured_import(
    current_file: str,
    imp: Dict[str, Any],
    repo_index: Dict[str, str],
) -> List[str]:
    """Resolve structured parser import records across Python, JS/TS, Java, and Go."""
    targets: Set[str] = set()
    kind = imp.get("kind", "")
    module = imp.get("module") or ""
    names = imp.get("names") or []
    level = int(imp.get("level") or 0)

    current_dir = Path(current_file).parent.as_posix()
    if current_dir == ".":
        current_dir = ""

    if kind == "import":
        if module in repo_index:
            targets.add(repo_index[module])
        elif current_dir:
            curr_dot = f"{current_dir.replace('/', '.')}.{module}".strip(".")
            if curr_dot in repo_index:
                targets.add(repo_index[curr_dot])
    elif kind == "import_from":
        if level > 0:
            curr_parts = current_dir.split("/") if current_dir else []
            pop_count = level - 1
            if pop_count <= len(curr_parts):
                target_base = curr_parts[: len(curr_parts) - pop_count] if pop_count > 0 else curr_parts
                if module:
                    target_base.extend(module.split("."))
                base_dot = ".".join(p for p in target_base if p)
                if base_dot in repo_index:
                    targets.add(repo_index[base_dot])
                for nm in names:
                    cand = f"{base_dot}.{nm}".strip(".")
                    if cand in repo_index:
                        targets.add(repo_index[cand])
        else:
            if module in repo_index:
                targets.add(repo_index[module])
            for nm in names:
                cand = f"{module}.{nm}".strip(".") if module else nm
                if cand in repo_index:
                    targets.add(repo_index[cand])
            if current_dir:
                curr_dot = f"{current_dir.replace('/', '.')}.{module}".strip(".")
                if curr_dot in repo_index:
                    targets.add(repo_index[curr_dot])
    elif kind in ("es_import", "require"):
        if module.startswith("."):
            joined = posixpath.normpath(f"{current_dir}/{module}" if current_dir else module)
            candidates = [joined, f"{joined}/index"]
            for ext in _JS_TS_EXTS:
                candidates.append(f"{joined}{ext}")
                candidates.append(f"{joined}/index{ext}")
            for cand in candidates:
                if cand in repo_index:
                    targets.add(repo_index[cand])
                    break
        elif module in repo_index:
            targets.add(repo_index[module])
    elif kind == "java_import":
        for k, v in repo_index.items():
            if k == module or k.endswith("." + module):
                targets.add(v)
    elif kind == "go_import":
        for k, v in repo_index.items():
            if k.startswith("go_pkg:") and (module == k[7:] or module.endswith("/" + k[7:])):
                targets.add(v)

    return list(targets)


def extract_file_dependencies(file_path: Path, rel_str: str, repo_index: Dict[str, str]) -> List[str]:
    """Parse source file and extract all internal repo dependencies."""
    dependencies: Set[str] = set()
    ext = file_path.suffix.lower()
    use_treesitter = (get_parser_backend() == "treesitter") or (ext != ".py")

    try:
        if use_treesitter:
            parsed = get_parser("treesitter").parse_file(file_path, rel_str)
            for imp in parsed.get("imports", []):
                for r in _resolve_structured_import(rel_str, imp, repo_index):
                    if r != rel_str:
                        dependencies.add(r)
        else:
            try:
                content = file_path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                content = file_path.read_text(encoding="latin-1", errors="replace")

            tree = ast.parse(content, filename=str(file_path))
            for node in ast.walk(tree):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    resolved = resolve_import_target(rel_str, node, repo_index)
                    for r in resolved:
                        if r != rel_str:  # Avoid self-loops
                            dependencies.add(r)
    except Exception:
        # Syntax error or unreadable: 0 dependencies
        pass

    return sorted(dependencies)


def build_dependency_graph(
    repo_path: Path,
    python_files: List[Path],
    output_dir: Optional[Path] = None,
) -> Tuple[nx.DiGraph, Dict[str, Any]]:
    """
    Build directed graph G where edge A -> B means 'A imports B'.
    Calculates in_degree, out_degree, pagerank, and circular dependencies.
    Saves graph data via nx.node_link_data to output_dir/graph.json.
    """
    G = nx.DiGraph()
    repo_index = build_repo_index(python_files)

    # Initialize all nodes
    file_strs = [p.as_posix() for p in python_files]
    for f in file_strs:
        G.add_node(f, id=f, name=Path(f).name)

    # Add edges concurrently
    import os
    from concurrent.futures import ThreadPoolExecutor

    def _extract_one(p: Path):
        rel_str = p.as_posix()
        deps = extract_file_dependencies(repo_path / p, rel_str, repo_index)
        return rel_str, deps

    workers = min(16, (os.cpu_count() or 4) * 2)
    with ThreadPoolExecutor(max_workers=workers) as executor:
        results = executor.map(_extract_one, python_files)
        for rel_str, deps in results:
            for dep in deps:
                if G.has_node(dep):
                    G.add_edge(rel_str, dep)

    # Calculate PageRank
    if len(G) > 0:
        try:
            pagerank_map = nx.pagerank(G, alpha=0.85, max_iter=200)
        except Exception:
            # Fallback if convergence issue
            pagerank_map = {node: 1.0 / len(G) for node in G.nodes()}
    else:
        pagerank_map = {}

    # Detect circular dependencies (strongly connected components with >1 node)
    sccs = list(nx.strongly_connected_components(G))
    circular_components = [sorted(list(c)) for c in sccs if len(c) > 1]

    # Node metrics dictionary
    node_metrics: Dict[str, Dict[str, Any]] = {}
    for node in G.nodes():
        in_deg = G.in_degree(node)    # files that import this node (dependents)
        out_deg = G.out_degree(node)  # files this node imports (dependencies)
        pr = round(pagerank_map.get(node, 0.0), 6)

        # Attach to node attributes for graph visualization
        G.nodes[node]["in_degree"] = in_deg
        G.nodes[node]["out_degree"] = out_deg
        G.nodes[node]["pagerank"] = pr

        node_metrics[node] = {
            "in_degree": in_deg,
            "out_degree": out_deg,
            "pagerank": pr,
        }

    # Prepare node-link data
    graph_data = nx.node_link_data(G)
    # Ensure both 'edges' and 'links' exist for D3 / cytoscape compatibility
    edges_list = graph_data.get("edges") or graph_data.get("links") or []
    graph_data["links"] = edges_list
    graph_data["edges"] = edges_list
    graph_data["circular_dependencies"] = circular_components

    if output_dir:
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "graph.json").write_text(json.dumps(graph_data, indent=2), encoding="utf-8")

    return G, {
        "node_metrics": node_metrics,
        "circular_dependencies": circular_components,
        "graph_data": graph_data,
    }
