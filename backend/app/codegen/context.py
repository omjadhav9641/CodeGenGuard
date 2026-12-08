import ast
from collections import Counter
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Set, Tuple

try:
    from backend.app.codegen.models import ChangeRequest, ContextSnippet, RetrievedContext
    from backend.app.config import get_parser_backend
    from backend.app.ingest import find_source_files
    from backend.app.parsers import get_parser
    from backend.app.rag.chunker import chunk_python_file_ast
    from backend.app.rag.safety import prepare_evidence_for_llm, redact_secrets, truncate_text
    from backend.app.rag.structured import find_mentioned_files
    from backend.app.storage import get_graph_store, get_result_store, get_vector_store
except ImportError:
    from app.codegen.models import ChangeRequest, ContextSnippet, RetrievedContext
    from app.config import get_parser_backend
    from app.ingest import find_source_files
    from app.parsers import get_parser
    from app.rag.chunker import chunk_python_file_ast
    from app.rag.safety import prepare_evidence_for_llm, redact_secrets, truncate_text
    from app.rag.structured import find_mentioned_files
    from app.storage import get_graph_store, get_result_store, get_vector_store

DEFAULT_CONTEXT_BUDGET_CHARS = 12000
DEFAULT_MAX_SNIPPET_CHARS = 2200

_STOP_WORDS = {
    "the", "and", "for", "with", "that", "this", "from", "into", "when", "where",
    "what", "which", "make", "update", "change", "add", "fix", "code", "file",
    "files", "function", "class", "method", "should", "must", "need", "also",
}


def _tokenize(text: str) -> Set[str]:
    tokens = re.findall(r"[a-zA-Z_][a-zA-Z0-9_]{2,}", text.lower())
    return {t for t in tokens if t not in _STOP_WORDS}


def _is_test_file(rel_path: str) -> bool:
    low = rel_path.lower().replace("\\", "/")
    parts = low.split("/")
    name = Path(low).name
    if any(p in ("test", "tests", "__tests__") for p in parts[:-1]):
        return True
    return (
        name.startswith("test_")
        or name.endswith(("_test.py", "_test.go", "test.java", "tests.java"))
        or ".test." in name
        or ".spec." in name
    )


def _safe_rel_path(rel_path: str) -> Optional[str]:
    cleaned = rel_path.strip().replace("\\", "/").lstrip("./")
    if not cleaned or cleaned.startswith("/") or ".." in Path(cleaned).parts:
        return None
    if ".git" in Path(cleaned).parts:
        return None
    return cleaned


def _resolve_repo_path(repo_id: str, data_dir: Path, status_data: Optional[Dict[str, Any]]) -> Optional[Path]:
    cloned = data_dir / "repos" / repo_id
    if cloned.is_dir():
        return cloned.resolve()
    if status_data and status_data.get("repo_input"):
        candidate = Path(str(status_data["repo_input"]))
        if candidate.is_dir():
            return candidate.resolve()
    return None


def _read_text_safe(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return path.read_text(encoding="latin-1", errors="replace")


def _extract_file_chunks(repo_path: Path, rel_path: str) -> List[Dict[str, Any]]:
    full_path = repo_path / rel_path
    if not full_path.is_file():
        return []
    ext = full_path.suffix.lower()
    parser_mode = get_parser_backend()
    try:
        if ext == ".py" and parser_mode != "treesitter":
            return chunk_python_file_ast(full_path, rel_path)
        parser = get_parser("treesitter" if ext != ".py" else None)
        chunks = parser.extract_chunks(full_path, rel_path)
        if chunks:
            return chunks
    except Exception:
        pass

    lines = _read_text_safe(full_path).splitlines()
    if not lines:
        return []
    end = min(len(lines), 100)
    snippet = "\n".join(lines[:end])
    return [
        {
            "file": rel_path,
            "lines": f"1-{end}",
            "type": "code_module",
            "symbol": Path(rel_path).stem,
            "text": f"# Module {rel_path} (lines 1-{end})\n" + redact_secrets(snippet),
        }
    ]


def _score_chunk_relevance(chunk: Dict[str, Any], req_tokens: Set[str], priority_files: Set[str]) -> float:
    score = 0.0
    f = str(chunk.get("file", ""))
    if f in priority_files:
        score += 5.0
    text_low = (str(chunk.get("symbol") or "") + " " + str(chunk.get("text") or "")).lower()
    if req_tokens:
        hits = sum(1 for tok in req_tokens if tok in text_low)
        score += hits * 1.5
    if chunk.get("type") in ("code_function", "code_class"):
        score += 0.5
    return score


def _collect_style_hints(repo_path: Optional[Path], files: List[str]) -> List[Dict[str, Any]]:
    """Extract real coding conventions from neighboring Python/JS/TS/Java/Go files."""
    if repo_path is None or not repo_path.is_dir():
        return []

    hints: List[Dict[str, Any]] = []
    for rel_file in files[:4]:
        full = repo_path / rel_file
        if not full.is_file():
            continue
        ext = full.suffix.lower()
        content = _read_text_safe(full)
        if ext == ".py":
            try:
                tree = ast.parse(content)
            except SyntaxError:
                continue
            funcs = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
            classes = [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]
            doc_funcs = sum(1 for f in funcs if ast.get_docstring(f))
            typed_funcs = sum(
                1 for f in funcs
                if f.returns is not None or any(a.annotation is not None for a in f.args.args if a.arg not in ("self", "cls"))
            )
            raised_exc: Counter = Counter()
            for node in ast.walk(tree):
                if isinstance(node, ast.Raise) and node.exc is not None:
                    if isinstance(node.exc, ast.Call) and isinstance(node.exc.func, ast.Name):
                        raised_exc[node.exc.func.id] += 1
                    elif isinstance(node.exc, ast.Name):
                        raised_exc[node.exc.id] += 1

            doc_style = "none"
            for f in funcs:
                ds = ast.get_docstring(f)
                if ds:
                    if ":param " in ds or ":returns:" in ds:
                        doc_style = "reST (:param/:returns:)"
                    elif "Args:" in ds or "Returns:" in ds:
                        doc_style = "Google (Args:/Returns:)"
                    elif "Parameters\n" in ds:
                        doc_style = "NumPy"
                    else:
                        doc_style = "plain triple-quoted"
                    break

            hints.append(
                {
                    "file": rel_file,
                    "language": "python",
                    "function_count": len(funcs),
                    "class_count": len(classes),
                    "docstring_coverage": round(doc_funcs / len(funcs), 2) if funcs else 0.0,
                    "docstring_style": doc_style,
                    "type_hint_coverage": round(typed_funcs / len(funcs), 2) if funcs else 0.0,
                    "common_exceptions": [name for name, _ in raised_exc.most_common(4)],
                }
            )
        else:
            lines = content.splitlines()
            has_jsdoc = any("/**" in ln for ln in lines[:120])
            uses_semicolons = sum(1 for ln in lines[:120] if ln.rstrip().endswith(";")) > 5
            hints.append(
                {
                    "file": rel_file,
                    "language": ext.lstrip("."),
                    "docstring_style": "JSDoc/Javadoc" if has_jsdoc else "comments",
                    "uses_semicolons": uses_semicolons,
                }
            )
    return hints


def retrieve_codegen_context(
    repo_id: str,
    data_dir: Path,
    change_request: ChangeRequest,
    budget_chars: int = DEFAULT_CONTEXT_BUDGET_CHARS,
) -> RetrievedContext:
    """
    Assemble budgeted, secret-redacted repository context for code generation
    by reading existing Risk, Quality, Git, Graph/Impact, and RAG VectorStore artifacts.
    Never writes to core stores.
    """
    result_store = get_result_store(data_dir)
    graph_store = get_graph_store(data_dir)
    vector_store = get_vector_store(data_dir)

    risk_data = result_store.get_risk_results(repo_id) or []
    metrics_data = result_store.get_metrics(repo_id) or []
    git_data = result_store.get_git_stats(repo_id) or []
    quality_report = result_store.get_quality_report(repo_id) or {}
    graph_data = graph_store.get_graph(repo_id)
    status_data = result_store.get_status(repo_id)

    if not risk_data and graph_data is None:
        raise FileNotFoundError(f"Repository '{repo_id}' has no analysis artifacts yet.")

    repo_path = _resolve_repo_path(repo_id, data_dir, status_data)

    risk_by_file = {r["file"]: r for r in risk_data if "file" in r}
    metrics_by_file = {m["file"]: m for m in metrics_data if "file" in m}
    git_by_file = {g["file"]: g for g in git_data if "file" in g}
    quality_by_file = {f["file"]: f for f in quality_report.get("files", []) if "file" in f}

    known_set: Set[str] = set(risk_by_file.keys()) | set(metrics_by_file.keys())
    if graph_data:
        known_set.update(n.get("id", "") for n in graph_data.get("nodes", []) if n.get("id"))
    if not known_set and repo_path is not None:
        known_set.update(p.as_posix() for p in find_source_files(repo_path))
    known_files = sorted(known_set)

    # 1. Rank relevant files: explicit targets -> mentioned -> vector search -> lexical fallback
    ranked_files: List[Tuple[str, str, float]] = []
    seen_ranked: Set[str] = set()

    def _add_candidate(path_str: str, reason: str, score: float) -> None:
        norm = _safe_rel_path(path_str)
        if not norm or norm in seen_ranked:
            return
        if norm in known_set or (repo_path is not None and (repo_path / norm).is_file()):
            seen_ranked.add(norm)
            ranked_files.append((norm, reason, score))

    for tf in change_request.target_files:
        _add_candidate(tf, "target_file", 1.0)

    for mf in find_mentioned_files(change_request.request, known_files):
        _add_candidate(mf, "mentioned_in_request", 0.9)

    vector_hits: List[Dict[str, Any]] = []
    if vector_store.has_index(repo_id):
        try:
            vector_hits = vector_store.similarity_search(repo_id, change_request.request, top_k=10)
            for hit in vector_hits:
                h_file = str(hit.get("file", ""))
                if h_file in known_set:
                    _add_candidate(h_file, "rag_vector_match", float(hit.get("score") or 0.5))
        except Exception:
            vector_hits = []

    req_tokens = _tokenize(change_request.request)
    if len(ranked_files) < 5 and known_files:
        lexical_candidates: List[Tuple[float, str]] = []
        for f in known_files:
            if f in seen_ranked:
                continue
            f_low = f.lower()
            stem_hits = sum(1 for tok in req_tokens if tok in f_low)
            if stem_hits > 0:
                lexical_candidates.append((float(stem_hits), f))
        lexical_candidates.sort(key=lambda item: (-item[0], len(item[1]), item[1]))
        for sc, f in lexical_candidates[:5]:
            _add_candidate(f, "path_keyword_match", min(0.85, 0.3 + 0.15 * sc))

    if not ranked_files and known_files:
        for r in risk_data[:3]:
            _add_candidate(r["file"], "highest_risk_fallback", 0.2)

    relevant_file_entries: List[Dict[str, Any]] = []
    priority_file_set: Set[str] = set()
    for path_str, reason, score in ranked_files[:8]:
        priority_file_set.add(path_str)
        r_info = risk_by_file.get(path_str, {})
        relevant_file_entries.append(
            {
                "file": path_str,
                "reason": reason,
                "relevance_score": round(score, 4),
                "risk_score": r_info.get("risk_score"),
                "risk_category": r_info.get("risk_category"),
            }
        )

    # 2. Compute dependents & outgoing imports (read-only)
    edges_key = "edges" if (graph_data and "edges" in graph_data) else "links"
    outgoing_by_file: Dict[str, List[str]] = {}
    incoming_by_file: Dict[str, List[str]] = {}
    if graph_data:
        for edge in graph_data.get(edges_key, []):
            src = edge.get("source")
            tgt = edge.get("target")
            if src and tgt:
                outgoing_by_file.setdefault(src, []).append(tgt)
                incoming_by_file.setdefault(tgt, []).append(src)

    dependents_map: Dict[str, Any] = {}
    for entry in relevant_file_entries[:5]:
        f = entry["file"]
        imp = graph_store.get_transitive_dependents(repo_id, f, max_depth=3)
        dependents_map[f] = {
            "found_in_graph": imp.get("found_in_graph", False),
            "total_impacted": imp.get("total_impacted", 0),
            "direct_count": imp.get("direct_count", 0),
            "indirect_count": imp.get("indirect_count", 0),
            "direct": imp.get("direct", [])[:10],
            "indirect": imp.get("indirect", [])[:10],
            "imports": sorted(set(outgoing_by_file.get(f, [])))[:15],
        }

    # 3. Discover related test files (by naming conventions and direct/indirect graph edges)
    all_test_files = [f for f in known_files if _is_test_file(f)]
    related_tests_ordered: List[str] = []
    seen_tests: Set[str] = set()

    def _add_test(tf: str) -> None:
        if tf not in seen_tests:
            seen_tests.add(tf)
            related_tests_ordered.append(tf)

    # First: tests directly named in relevant_files or matching target file stems
    for e in relevant_file_entries:
        if _is_test_file(e["file"]):
            _add_test(e["file"])

    target_stems = {
        Path(e["file"]).stem.lower().lstrip("_")
        for e in relevant_file_entries
        if not _is_test_file(e["file"])
    }
    for tf in all_test_files:
        tf_low = tf.lower()
        if any(stem and len(stem) >= 3 and stem in tf_low for stem in target_stems):
            _add_test(tf)

    # Second: direct dependents that are test files, then indirect dependents
    for bucket in ("direct", "indirect"):
        for _, dep_info in dependents_map.items():
            for item in dep_info.get(bucket, []):
                dep_file = item.get("file", "")
                if dep_file and _is_test_file(dep_file):
                    _add_test(dep_file)

    # Fallback: include general test files if none matched directly so style is visible
    if not related_tests_ordered and all_test_files:
        for tf in all_test_files[:2]:
            _add_test(tf)
    related_tests = related_tests_ordered[:8]

    # 4. Assemble code + test + metadata snippets with priority & secret redaction
    raw_snippets: List[Dict[str, Any]] = []
    seen_snippet_keys: Set[Tuple[str, str]] = set()

    def _append_chunk(chunk: Dict[str, Any], score: Optional[float] = None) -> None:
        key = (str(chunk.get("file", "")), str(chunk.get("lines", "")))
        if key in seen_snippet_keys:
            return
        seen_snippet_keys.add(key)
        item = dict(chunk)
        if score is not None:
            item["score"] = round(float(score), 4)
        raw_snippets.append(item)

    if repo_path is not None:
        non_test_targets = [e["file"] for e in relevant_file_entries if not _is_test_file(e["file"])][:4]
        for target_f in non_test_targets or [e["file"] for e in relevant_file_entries[:3]]:
            # Include redacted top-of-file module header (imports/constants) for accurate patching
            full_target = repo_path / target_f
            if full_target.is_file():
                hdr_lines = _read_text_safe(full_target).splitlines()[:25]
                if hdr_lines:
                    _append_chunk(
                        {
                            "file": target_f,
                            "lines": f"1-{len(hdr_lines)}",
                            "type": "code_header",
                            "symbol": Path(target_f).stem,
                            "text": f"# Header {target_f} (lines 1-{len(hdr_lines)})\n"
                            + redact_secrets("\n".join(hdr_lines)),
                        },
                        score=6.0 if target_f in priority_file_set else 3.0,
                    )
            file_chunks = _extract_file_chunks(repo_path, target_f)
            scored_chunks = sorted(
                file_chunks,
                key=lambda c: (-_score_chunk_relevance(c, req_tokens, priority_file_set), c.get("lines", "")),
            )
            for c in scored_chunks[:3]:
                _append_chunk(c, score=_score_chunk_relevance(c, req_tokens, priority_file_set))

    for hit in vector_hits:
        if hit.get("type") in ("code_function", "code_class", "code_module"):
            _append_chunk(hit, score=hit.get("score"))

    if repo_path is not None:
        for tf in related_tests[:2]:
            test_chunks = _extract_file_chunks(repo_path, tf)
            for c in test_chunks[:1]:
                test_item = dict(c)
                test_item["type"] = "related_test"
                _append_chunk(test_item, score=0.4)

    prepared = prepare_evidence_for_llm(
        raw_snippets,
        max_chunk_chars=DEFAULT_MAX_SNIPPET_CHARS,
        max_total_chars=budget_chars,
    )

    snippets = [
        ContextSnippet(
            file=str(item.get("file", "")),
            lines=str(item.get("lines", "1-1")),
            type=str(item.get("type", "code_module")),
            symbol=item.get("symbol"),
            score=item.get("score"),
            text=str(item.get("text", "")),
        )
        for item in prepared
    ]

    # 5. Per-file risk, quality, and git summaries
    risk_summary: Dict[str, Any] = {}
    quality_summary: Dict[str, Any] = {}
    git_summary: Dict[str, Any] = {}

    for entry in relevant_file_entries:
        f = entry["file"]
        r = risk_by_file.get(f)
        if r:
            risk_summary[f] = {
                "risk_score": r.get("risk_score"),
                "risk_category": r.get("risk_category"),
                "cc_max": r.get("cc_max"),
                "cc_avg": r.get("cc_avg"),
                "loc": r.get("loc"),
                "in_degree": r.get("in_degree"),
                "out_degree": r.get("out_degree"),
                "explanation": redact_secrets(str(r.get("explanation", ""))),
            }
        q = quality_by_file.get(f)
        if q:
            quality_summary[f] = {
                "tech_debt_score": q.get("tech_debt_score"),
                "tech_debt_level": q.get("tech_debt_level"),
                "smell_count": q.get("smell_count"),
                "smells": [
                    {
                        "type": s.get("type"),
                        "severity": s.get("severity"),
                        "line": s.get("line"),
                        "end_line": s.get("end_line"),
                        "symbol": s.get("symbol"),
                        "reason": truncate_text(redact_secrets(str(s.get("reason", ""))), max_chars=240),
                    }
                    for s in q.get("smells", [])[:6]
                ],
            }
        g = git_by_file.get(f) or r
        if g and ("commit_count" in g or "churn" in g):
            git_summary[f] = {
                "commit_count": g.get("commit_count", 0),
                "churn": g.get("churn", 0),
                "commits_last_90_days": g.get("commits_last_90_days", 0),
                "bug_fix_commits": g.get("bug_fix_commits", 0),
                "contributor_count": g.get("contributor_count", 0),
                "last_commit_date": g.get("last_commit_date"),
            }

    style_hints = _collect_style_hints(repo_path, [e["file"] for e in relevant_file_entries])

    sources: List[Dict[str, str]] = []
    seen_sources: Set[Tuple[str, str, str]] = set()
    for s in snippets:
        skey = (s.file, s.lines, s.type)
        if skey not in seen_sources:
            seen_sources.add(skey)
            sources.append({"file": s.file, "lines": s.lines, "type": s.type})

    total_chars = sum(len(s.text) for s in snippets)

    return RetrievedContext(
        repo_id=repo_id,
        request=redact_secrets(change_request.request),
        relevant_files=relevant_file_entries,
        snippets=snippets,
        dependents=dependents_map,
        related_tests=related_tests,
        style_hints=style_hints,
        risk_summary=risk_summary,
        quality_summary=quality_summary,
        git_summary=git_summary,
        sources=sources,
        total_chars=total_chars,
        budget_chars=budget_chars,
        redacted=True,
    )
