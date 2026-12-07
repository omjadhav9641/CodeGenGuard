import ast
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

import networkx as nx

try:
    from backend.app.impact import compute_change_impact
    from backend.app.ingest import SKIP_DIR_NAMES
    from backend.app.rag.safety import redact_secrets, truncate_text
except ImportError:
    from app.impact import compute_change_impact
    from app.ingest import SKIP_DIR_NAMES
    from app.rag.safety import redact_secrets, truncate_text


def _read_text_safe(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return path.read_text(encoding="latin-1", errors="replace")


def chunk_python_file_ast(file_path: Path, rel_path: str) -> List[Dict[str, Any]]:
    """
    Split a Python file into function/class chunks using Python's AST,
    preserving exact file path and line numbers (`start-end`).
    """
    content = _read_text_safe(file_path)
    lines = content.splitlines()
    if not lines:
        return []

    chunks: List[Dict[str, Any]] = []
    try:
        tree = ast.parse(content, filename=str(file_path))
    except Exception:
        # Fallback to fixed line windows if file has a syntax error
        for start in range(0, len(lines), 80):
            end = min(len(lines), start + 80)
            snippet = "\n".join(lines[start:end]).strip()
            if snippet:
                chunks.append(
                    {
                        "file": rel_path,
                        "lines": f"{start + 1}-{end}",
                        "type": "code_module",
                        "symbol": Path(rel_path).stem,
                        "text": f"# File: {rel_path} (lines {start + 1}-{end})\n"
                        + truncate_text(redact_secrets(snippet)),
                    }
                )
        return chunks

    def _slice_lines(start_ln: int, end_ln: int) -> str:
        s = max(1, start_ln)
        e = min(len(lines), end_ln)
        return "\n".join(lines[s - 1 : e])

    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            end_ln = getattr(node, "end_lineno", node.lineno) or node.lineno
            span = end_ln - node.lineno + 1
            cls_text = _slice_lines(node.lineno, end_ln)
            chunks.append(
                {
                    "file": rel_path,
                    "lines": f"{node.lineno}-{end_ln}",
                    "type": "code_class",
                    "symbol": node.name,
                    "text": f"# Class {node.name} in {rel_path} (lines {node.lineno}-{end_ln})\n"
                    + truncate_text(redact_secrets(cls_text)),
                }
            )
            # For large classes, also index individual methods for finer retrieval
            if span > 60:
                for child in node.body:
                    if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        m_end = getattr(child, "end_lineno", child.lineno) or child.lineno
                        m_text = _slice_lines(child.lineno, m_end)
                        chunks.append(
                            {
                                "file": rel_path,
                                "lines": f"{child.lineno}-{m_end}",
                                "type": "code_function",
                                "symbol": f"{node.name}.{child.name}",
                                "text": (
                                    f"# Method {node.name}.{child.name} in {rel_path} "
                                    f"(lines {child.lineno}-{m_end})\n"
                                    + truncate_text(redact_secrets(m_text))
                                ),
                            }
                        )
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            end_ln = getattr(node, "end_lineno", node.lineno) or node.lineno
            fn_text = _slice_lines(node.lineno, end_ln)
            chunks.append(
                {
                    "file": rel_path,
                    "lines": f"{node.lineno}-{end_ln}",
                    "type": "code_function",
                    "symbol": node.name,
                    "text": f"# Function {node.name} in {rel_path} (lines {node.lineno}-{end_ln})\n"
                    + truncate_text(redact_secrets(fn_text)),
                }
            )

    # Also capture module-level definitions/constants if no top-level classes/functions
    # or if module has significant top-level header.
    if not chunks:
        snippet = "\n".join(lines[:120])
        chunks.append(
            {
                "file": rel_path,
                "lines": f"1-{min(len(lines), 120)}",
                "type": "code_module",
                "symbol": Path(rel_path).stem,
                "text": f"# Module {rel_path} (lines 1-{min(len(lines), 120)})\n"
                + truncate_text(redact_secrets(snippet)),
            }
        )

    return chunks


def chunk_docs_in_repo(repo_path: Path, max_doc_files: int = 30) -> List[Dict[str, Any]]:
    """Index README and markdown/rst documentation files with line-range metadata."""
    chunks: List[Dict[str, Any]] = []
    doc_paths: List[Path] = []
    repo_root = repo_path.resolve()

    for root, dirs, files in os.walk(repo_root, topdown=True):
        dirs[:] = [d for d in dirs if d.lower() not in SKIP_DIR_NAMES and not d.lower().endswith(".egg-info")]
        for fname in files:
            low = fname.lower()
            if low.endswith((".md", ".rst")) or low.startswith("readme"):
                p = Path(root) / fname
                try:
                    if p.stat().st_size <= 256 * 1024:
                        doc_paths.append(p)
                except OSError:
                    pass

    doc_paths.sort(key=lambda p: (0 if "readme" in p.name.lower() else 1, p.relative_to(repo_root).as_posix()))
    for doc_p in doc_paths[:max_doc_files]:
        rel_str = doc_p.relative_to(repo_root).as_posix()
        lines = _read_text_safe(doc_p).splitlines()
        if not lines:
            continue

        section_start = 1
        buf: List[str] = []
        for idx, line in enumerate(lines, start=1):
            is_heading = line.lstrip().startswith("#") and buf
            if (is_heading or sum(len(x) + 1 for x in buf) > 1100) and buf:
                text = "\n".join(buf).strip()
                if text:
                    chunks.append(
                        {
                            "file": rel_str,
                            "lines": f"{section_start}-{idx - 1}",
                            "type": "docs",
                            "symbol": None,
                            "text": f"# Docs: {rel_str} (lines {section_start}-{idx - 1})\n"
                            + truncate_text(redact_secrets(text)),
                        }
                    )
                section_start = idx
                buf = []
            buf.append(line)

        if buf:
            text = "\n".join(buf).strip()
            if text:
                chunks.append(
                    {
                        "file": rel_str,
                        "lines": f"{section_start}-{len(lines)}",
                        "type": "docs",
                        "symbol": None,
                        "text": f"# Docs: {rel_str} (lines {section_start}-{len(lines)})\n"
                        + truncate_text(redact_secrets(text)),
                    }
                )

    return chunks


def build_repo_knowledge_chunks(
    repo_id: str,
    repo_path: Optional[Path],
    data_dir: Path,
    py_files: Optional[List[Path]] = None,
) -> List[Dict[str, Any]]:
    """
    Build all RAG chunks for a repository:
      - AST function/class code chunks
      - README / documentation chunks
      - Per-file metrics + risk + quality summaries
      - Graph dependency facts (who imports whom)
      - Change-impact summaries for core files
    """
    try:
        from backend.app.storage import get_graph_store, get_result_store
    except ImportError:
        from app.storage import get_graph_store, get_result_store

    chunks: List[Dict[str, Any]] = []
    result_store = get_result_store(data_dir)
    graph_store = get_graph_store(data_dir)

    # 1. Code chunks & docs chunks from repository files
    if repo_path and repo_path.is_dir():
        try:
            from backend.app.config import get_parser_backend
            from backend.app.ingest import find_source_files
            from backend.app.parsers import get_parser
        except ImportError:
            from app.config import get_parser_backend
            from app.ingest import find_source_files
            from app.parsers import get_parser

        if py_files is None:
            py_files = find_source_files(repo_path)

        parser_mode = get_parser_backend()
        for rel_p in py_files:
            full_p = repo_path / rel_p
            if full_p.is_file():
                ext = full_p.suffix.lower()
                if parser_mode == "treesitter" or ext != ".py":
                    parser = get_parser("treesitter" if ext != ".py" else None)
                    chunks.extend(parser.extract_chunks(full_p, rel_p.as_posix()))
                else:
                    chunks.extend(chunk_python_file_ast(full_p, rel_p.as_posix()))

        chunks.extend(chunk_docs_in_repo(repo_path))

    # 2. Metrics + risk summary chunks
    quality_by_file: Dict[str, Dict[str, Any]] = {}
    q_data = result_store.get_quality_report(repo_id)
    if q_data:
        quality_by_file = {f["file"]: f for f in q_data.get("files", [])}

    risk_records = result_store.get_risk_results(repo_id)
    if risk_records:
        for r in risk_records:
            f_str = r["file"]
            q_info = quality_by_file.get(f_str)
            q_line = (
                f" Tech debt score={q_info['tech_debt_score']} ({q_info['tech_debt_level']}), smells={q_info['smell_count']}."
                if q_info
                else ""
            )
            summary_text = (
                f"File metrics & risk for {f_str}: "
                f"LOC={r.get('loc')}, functions={r.get('num_functions')}, classes={r.get('num_classes')}, "
                f"cc_max={r.get('cc_max')}, cc_avg={r.get('cc_avg')}, "
                f"commits={r.get('commit_count')}, churn={r.get('churn')}, "
                f"bug_fix_commits={r.get('bug_fix_commits')}, contributors={r.get('contributor_count')}, "
                f"in_degree={r.get('in_degree')}, out_degree={r.get('out_degree')}, pagerank={r.get('pagerank')}. "
                f"Heuristic risk_score={r.get('risk_score')} ({r.get('risk_category')}): {r.get('explanation')}{q_line}"
            )
            chunks.append(
                {
                    "file": f_str,
                    "lines": "1-1",
                    "type": "metrics_risk",
                    "symbol": None,
                    "text": summary_text,
                }
            )

    # 3. Graph facts + impact results
    raw_graph = graph_store.get_graph(repo_id)
    if raw_graph:
        try:
            edges_key = "edges" if "edges" in raw_graph else "links"
            G = nx.node_link_graph(raw_graph, edges=edges_key)
            cycles = raw_graph.get("circular_dependencies") or []

            for node in sorted(G.nodes()):
                imports = sorted(G.successors(node))
                dependents = sorted(G.predecessors(node))
                node_cycles = [c for c in cycles if node in c]
                cycle_str = (
                    f" Circular dependencies: {node_cycles}." if node_cycles else ""
                )
                chunks.append(
                    {
                        "file": node,
                        "lines": "1-1",
                        "type": "graph",
                        "symbol": None,
                        "text": (
                            f"Dependency graph for {node}: "
                            f"imports ({len(imports)}): {', '.join(imports[:15]) or 'none'}; "
                            f"imported by ({len(dependents)}): {', '.join(dependents[:15]) or 'none'}."
                            f"{cycle_str}"
                        ),
                    }
                )

            # Impact chunks for files that have dependents (top 60 by in_degree)
            impact_candidates = sorted(
                (n for n in G.nodes() if G.in_degree(n) > 0),
                key=lambda n: (-G.in_degree(n), n),
            )[:60]
            for node in impact_candidates:
                imp = compute_change_impact(G, node, max_depth=3)
                direct_files = [d["file"] for d in imp["direct"][:10]]
                indirect_files = [d["file"] for d in imp["indirect"][:10]]
                chunks.append(
                    {
                        "file": node,
                        "lines": "1-1",
                        "type": "impact",
                        "symbol": None,
                        "text": (
                            f"Change impact if {node} changes (depth<=3): "
                            f"total_impacted={imp['total_impacted']} "
                            f"(direct={imp['direct_count']}, indirect={imp['indirect_count']}). "
                            f"Direct dependents: {', '.join(direct_files) or 'none'}. "
                            f"Indirect dependents: {', '.join(indirect_files) or 'none'}."
                        ),
                    }
                )
        except Exception:
            pass

    return chunks
