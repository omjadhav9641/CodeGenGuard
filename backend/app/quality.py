import ast
import hashlib
import json
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import radon.complexity as cc
from radon.visitors import Function

LONG_FUNCTION_THRESHOLD = 50
LARGE_CLASS_LINES_THRESHOLD = 300
LARGE_CLASS_METHODS_THRESHOLD = 20
HIGH_COMPLEXITY_THRESHOLD = 10
TOO_MANY_PARAMS_THRESHOLD = 5
DEEP_NESTING_THRESHOLD = 4
DUPLICATE_WINDOW_LINES = 6
MISSING_DOCSTRING_RATIO_THRESHOLD = 0.5

SEVERITY_WEIGHTS = {
    "High": 20.0,
    "Medium": 10.0,
    "Low": 4.0,
}

SCORING_FORMULA_DOC = (
    "Rule-based indicator in [0, 100] (not hours of debt): "
    "min(100.0, high_smells * 20 + medium_smells * 10 + low_smells * 4 + missing_docstring_ratio * 10). "
    "Levels: Low (< 25), Medium (25 - 54.99), High (>= 55)."
)

_NESTING_NODES = (
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.With,
    ast.AsyncWith,
    ast.Try,
)
if hasattr(ast, "Match"):
    _NESTING_NODES = _NESTING_NODES + (ast.Match,)  # type: ignore[assignment]


def _read_text_safe(file_path: Path) -> str:
    try:
        return file_path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return file_path.read_text(encoding="latin-1", errors="replace")


def _count_parameters(node: ast.FunctionDef | ast.AsyncFunctionDef, is_method: bool) -> int:
    """Count function parameters, excluding receiver (`self`/`cls`) on class methods."""
    args = node.args
    pos_and_reg = list(getattr(args, "posonlyargs", [])) + list(args.args)
    if is_method and pos_and_reg and pos_and_reg[0].arg in ("self", "cls"):
        pos_and_reg = pos_and_reg[1:]
    total = len(pos_and_reg) + len(args.kwonlyargs)
    if args.vararg is not None:
        total += 1
    if args.kwarg is not None:
        total += 1
    return total


def _max_block_nesting(stmts: List[ast.stmt], depth: int = 0) -> Tuple[int, Optional[int]]:
    """
    Compute maximum control-flow nesting depth inside a list of statements.
    Treats `elif` chains as the same depth rather than artificially inflating nesting.
    Returns (max_depth, line_of_deepest_block).
    """
    best_depth = depth
    best_line: Optional[int] = None

    for stmt in stmts:
        if isinstance(stmt, ast.If):
            cur = stmt
            while cur is not None:
                d = depth + 1
                if d > best_depth:
                    best_depth = d
                    best_line = cur.lineno
                sub_d, sub_line = _max_block_nesting(cur.body, d)
                if sub_d > best_depth:
                    best_depth = sub_d
                    best_line = sub_line
                # Handle elif vs else
                if len(cur.orelse) == 1 and isinstance(cur.orelse[0], ast.If):
                    cur = cur.orelse[0]
                else:
                    if cur.orelse:
                        else_d, else_line = _max_block_nesting(cur.orelse, d)
                        if else_d > best_depth:
                            best_depth = else_d
                            best_line = else_line
                    cur = None
        elif isinstance(stmt, _NESTING_NODES):
            d = depth + 1
            if d > best_depth:
                best_depth = d
                best_line = getattr(stmt, "lineno", None)

            child_lists: List[List[ast.stmt]] = []
            for attr in ("body", "orelse", "finalbody"):
                val = getattr(stmt, attr, None)
                if isinstance(val, list) and val:
                    child_lists.append(val)
            handlers = getattr(stmt, "handlers", None)
            if isinstance(handlers, list):
                for h in handlers:
                    if getattr(h, "body", None):
                        child_lists.append(h.body)
            cases = getattr(stmt, "cases", None)
            if isinstance(cases, list):
                for c in cases:
                    if getattr(c, "body", None):
                        child_lists.append(c.body)

            for child in child_lists:
                sub_d, sub_line = _max_block_nesting(child, d)
                if sub_d > best_depth:
                    best_depth = sub_d
                    best_line = sub_line
        elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            # Nested definitions are evaluated independently when walking definitions.
            continue

    return best_depth, best_line


def _extract_normalized_windows(
    content: str, window_size: int = DUPLICATE_WINDOW_LINES
) -> List[Tuple[str, int, int]]:
    """
    Normalize non-empty, non-comment lines and return 6-line sliding window hashes
    with (digest, start_line, end_line).
    """
    norm_lines: List[Tuple[int, str]] = []
    for idx, raw in enumerate(content.splitlines(), start=1):
        stripped = " ".join(raw.strip().split())
        if not stripped or stripped.startswith("#"):
            continue
        norm_lines.append((idx, stripped))

    if len(norm_lines) < window_size:
        return []

    windows: List[Tuple[str, int, int]] = []
    for i in range(len(norm_lines) - window_size + 1):
        chunk = norm_lines[i : i + window_size]
        joined = "\n".join(text for _, text in chunk)
        digest = hashlib.blake2b(joined.encode("utf-8"), digest_size=12).hexdigest()
        windows.append((digest, chunk[0][0], chunk[-1][0]))
    return windows


def _collect_ast_smells_for_file(
    file_path: Path,
    rel_str: str,
    file_metrics: Dict[str, Any],
) -> Dict[str, Any]:
    """Inspect a single Python file with AST & existing metrics for quality indicators."""
    smells: List[Dict[str, Any]] = []
    content = _read_text_safe(file_path)
    loc = int(file_metrics.get("loc") or len(content.splitlines()))
    cc_max = float(file_metrics.get("cc_max") or 0)
    cc_avg = float(file_metrics.get("cc_avg") or 0.0)

    # High complexity indicator (uses existing metrics)
    if cc_max > HIGH_COMPLEXITY_THRESHOLD:
        sev = "High" if cc_max > 20 else "Medium"
        smells.append(
            {
                "type": "high_complexity",
                "severity": sev,
                "file": rel_str,
                "line": 1,
                "end_line": loc or 1,
                "symbol": None,
                "value": cc_max,
                "threshold": HIGH_COMPLEXITY_THRESHOLD,
                "reason": (
                    f"Peak cyclomatic complexity is {int(cc_max)} "
                    f"(average {cc_avg}, threshold {HIGH_COMPLEXITY_THRESHOLD})."
                ),
            }
        )

    documentable_items = 0
    missing_docstrings = 0
    windows: List[Tuple[str, int, int]] = []

    if not rel_str.lower().endswith(".py"):
        try:
            from backend.app.parsers import get_parser
        except ImportError:
            from app.parsers import get_parser

        parsed = get_parser("treesitter").parse_file(file_path, rel_str)
        for fn in parsed.get("functions", []):
            start_ln = int(fn["start_line"])
            end_ln = int(fn["end_line"])
            fn_lines = end_ln - start_ln + 1
            fn_name = fn["name"]
            fn_params = int(fn.get("params", 0))
            fn_cc = int(fn.get("complexity", 1))
            if fn_lines > LONG_FUNCTION_THRESHOLD:
                smells.append(
                    {
                        "type": "long_function",
                        "severity": "High" if fn_lines > 100 else "Medium",
                        "file": rel_str,
                        "line": start_ln,
                        "end_line": end_ln,
                        "symbol": fn_name,
                        "value": fn_lines,
                        "threshold": LONG_FUNCTION_THRESHOLD,
                        "reason": f"Function '{fn_name}' spans {fn_lines} lines (threshold: {LONG_FUNCTION_THRESHOLD}).",
                    }
                )
            if fn_params > TOO_MANY_PARAMS_THRESHOLD:
                smells.append(
                    {
                        "type": "too_many_parameters",
                        "severity": "High" if fn_params > 8 else "Medium",
                        "file": rel_str,
                        "line": start_ln,
                        "end_line": end_ln,
                        "symbol": fn_name,
                        "value": fn_params,
                        "threshold": TOO_MANY_PARAMS_THRESHOLD,
                        "reason": f"Function '{fn_name}' accepts {fn_params} parameters (threshold: {TOO_MANY_PARAMS_THRESHOLD}).",
                    }
                )
            if fn_cc > HIGH_COMPLEXITY_THRESHOLD:
                smells.append(
                    {
                        "type": "complex_function",
                        "severity": "High" if fn_cc > 20 else "Medium",
                        "file": rel_str,
                        "line": start_ln,
                        "end_line": end_ln,
                        "symbol": fn_name,
                        "value": fn_cc,
                        "threshold": HIGH_COMPLEXITY_THRESHOLD,
                        "reason": f"Function '{fn_name}' has cyclomatic complexity {fn_cc} (threshold: {HIGH_COMPLEXITY_THRESHOLD}).",
                    }
                )
        for cls in parsed.get("classes", []):
            c_start = int(cls["start_line"])
            c_end = int(cls["end_line"])
            c_lines = c_end - c_start + 1
            if c_lines > LARGE_CLASS_LINES_THRESHOLD:
                smells.append(
                    {
                        "type": "large_class",
                        "severity": "High" if c_lines > 500 else "Medium",
                        "file": rel_str,
                        "line": c_start,
                        "end_line": c_end,
                        "symbol": cls["name"],
                        "value": c_lines,
                        "threshold": LARGE_CLASS_LINES_THRESHOLD,
                        "reason": f"Class '{cls['name']}' is overly large ({c_lines} lines).",
                    }
                )
        windows = _extract_normalized_windows(content)
        return {
            "file": rel_str,
            "loc": loc,
            "cc_max": cc_max,
            "documentable_items": 0,
            "missing_docstrings": 0,
            "missing_docstring_ratio": 0.0,
            "smells": smells,
            "windows": windows,
            "parse_failed": bool(parsed.get("parse_failed")),
            "parse_error": parsed.get("error"),
        }

    try:
        tree = ast.parse(content, filename=str(file_path))
    except Exception as exc:
        return {
            "file": rel_str,
            "loc": loc,
            "cc_max": cc_max,
            "documentable_items": 0,
            "missing_docstrings": 0,
            "missing_docstring_ratio": 0.0,
            "smells": smells,
            "windows": windows,
            "parse_failed": True,
            "parse_error": f"{type(exc).__name__}: {exc}",
        }

    # Module docstring
    if loc > 0:
        documentable_items += 1
        if not ast.get_docstring(tree):
            missing_docstrings += 1

    # Per-function complexity lookup via radon for exact function attribution
    func_cc_map: Dict[Tuple[str, int], int] = {}
    try:
        visitor = cc.ComplexityVisitor.from_code(content)
        for blk in visitor.blocks:
            if isinstance(blk, Function):
                func_cc_map[(blk.name, blk.lineno)] = blk.complexity
    except Exception:
        pass

    def _visit_body(stmts: List[ast.stmt], class_name: Optional[str] = None) -> None:
        nonlocal documentable_items, missing_docstrings
        for node in stmts:
            if isinstance(node, ast.ClassDef):
                documentable_items += 1
                if not ast.get_docstring(node):
                    missing_docstrings += 1

                end_ln = getattr(node, "end_lineno", node.lineno) or node.lineno
                cls_lines = end_ln - node.lineno + 1
                methods = [
                    child
                    for child in node.body
                    if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
                ]
                method_count = len(methods)

                if cls_lines > LARGE_CLASS_LINES_THRESHOLD or method_count > LARGE_CLASS_METHODS_THRESHOLD:
                    sev = (
                        "High"
                        if (cls_lines > 500 or method_count > 30)
                        else "Medium"
                    )
                    reasons = []
                    if cls_lines > LARGE_CLASS_LINES_THRESHOLD:
                        reasons.append(f"{cls_lines} lines (> {LARGE_CLASS_LINES_THRESHOLD})")
                    if method_count > LARGE_CLASS_METHODS_THRESHOLD:
                        reasons.append(f"{method_count} methods (> {LARGE_CLASS_METHODS_THRESHOLD})")
                    smells.append(
                        {
                            "type": "large_class",
                            "severity": sev,
                            "file": rel_str,
                            "line": node.lineno,
                            "end_line": end_ln,
                            "symbol": node.name,
                            "value": {"lines": cls_lines, "methods": method_count},
                            "threshold": {
                                "lines": LARGE_CLASS_LINES_THRESHOLD,
                                "methods": LARGE_CLASS_METHODS_THRESHOLD,
                            },
                            "reason": f"Class '{node.name}' is oversized: {', '.join(reasons)}.",
                        }
                    )

                _visit_body(node.body, class_name=node.name)

            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qual_name = f"{class_name}.{node.name}" if class_name else node.name
                documentable_items += 1
                if not ast.get_docstring(node):
                    missing_docstrings += 1

                end_ln = getattr(node, "end_lineno", node.lineno) or node.lineno
                fn_lines = end_ln - node.lineno + 1
                if fn_lines > LONG_FUNCTION_THRESHOLD:
                    sev = "High" if fn_lines > 100 else "Medium"
                    smells.append(
                        {
                            "type": "long_function",
                            "severity": sev,
                            "file": rel_str,
                            "line": node.lineno,
                            "end_line": end_ln,
                            "symbol": qual_name,
                            "value": fn_lines,
                            "threshold": LONG_FUNCTION_THRESHOLD,
                            "reason": (
                                f"Function '{qual_name}' spans {fn_lines} lines "
                                f"(threshold: {LONG_FUNCTION_THRESHOLD})."
                            ),
                        }
                    )

                param_count = _count_parameters(node, is_method=class_name is not None)
                if param_count > TOO_MANY_PARAMS_THRESHOLD:
                    sev = "High" if param_count > 8 else "Medium"
                    smells.append(
                        {
                            "type": "too_many_parameters",
                            "severity": sev,
                            "file": rel_str,
                            "line": node.lineno,
                            "end_line": end_ln,
                            "symbol": qual_name,
                            "value": param_count,
                            "threshold": TOO_MANY_PARAMS_THRESHOLD,
                            "reason": (
                                f"Function '{qual_name}' accepts {param_count} parameters "
                                f"(threshold: {TOO_MANY_PARAMS_THRESHOLD})."
                            ),
                        }
                    )

                max_nest, nest_line = _max_block_nesting(node.body, depth=0)
                if max_nest > DEEP_NESTING_THRESHOLD:
                    sev = "High" if max_nest > 6 else "Medium"
                    smells.append(
                        {
                            "type": "deep_nesting",
                            "severity": sev,
                            "file": rel_str,
                            "line": nest_line or node.lineno,
                            "end_line": end_ln,
                            "symbol": qual_name,
                            "value": max_nest,
                            "threshold": DEEP_NESTING_THRESHOLD,
                            "reason": (
                                f"Function '{qual_name}' has control-flow nesting depth {max_nest} "
                                f"(threshold: {DEEP_NESTING_THRESHOLD})."
                            ),
                        }
                    )

                fn_cc = func_cc_map.get((node.name, node.lineno))
                if fn_cc is not None and fn_cc > HIGH_COMPLEXITY_THRESHOLD:
                    sev = "High" if fn_cc > 20 else "Medium"
                    smells.append(
                        {
                            "type": "complex_function",
                            "severity": sev,
                            "file": rel_str,
                            "line": node.lineno,
                            "end_line": end_ln,
                            "symbol": qual_name,
                            "value": fn_cc,
                            "threshold": HIGH_COMPLEXITY_THRESHOLD,
                            "reason": (
                                f"Function '{qual_name}' has cyclomatic complexity {fn_cc} "
                                f"(threshold: {HIGH_COMPLEXITY_THRESHOLD})."
                            ),
                        }
                    )

                _visit_body(node.body, class_name=None)

    _visit_body(tree.body, class_name=None)

    # Also check module-level deep nesting
    mod_nest, mod_nest_line = _max_block_nesting(tree.body, depth=0)
    if mod_nest > DEEP_NESTING_THRESHOLD:
        sev = "High" if mod_nest > 6 else "Medium"
        smells.append(
            {
                "type": "deep_nesting",
                "severity": sev,
                "file": rel_str,
                "line": mod_nest_line or 1,
                "end_line": loc or 1,
                "symbol": "<module>",
                "value": mod_nest,
                "threshold": DEEP_NESTING_THRESHOLD,
                "reason": (
                    f"Module-level code reaches nesting depth {mod_nest} "
                    f"(threshold: {DEEP_NESTING_THRESHOLD})."
                ),
            }
        )

    missing_ratio = round(missing_docstrings / documentable_items, 4) if documentable_items > 0 else 0.0
    if documentable_items > 0 and missing_ratio > MISSING_DOCSTRING_RATIO_THRESHOLD:
        sev = "Medium" if (missing_ratio >= 0.8 and documentable_items >= 3) else "Low"
        smells.append(
            {
                "type": "missing_docstrings",
                "severity": sev,
                "file": rel_str,
                "line": 1,
                "end_line": loc or 1,
                "symbol": None,
                "value": missing_ratio,
                "threshold": MISSING_DOCSTRING_RATIO_THRESHOLD,
                "reason": (
                    f"{missing_docstrings}/{documentable_items} documentable items "
                    f"({round(missing_ratio * 100, 1)}%) are missing docstrings."
                ),
            }
        )

    windows = _extract_normalized_windows(content, DUPLICATE_WINDOW_LINES)

    return {
        "file": rel_str,
        "loc": loc,
        "cc_max": cc_max,
        "documentable_items": documentable_items,
        "missing_docstrings": missing_docstrings,
        "missing_docstring_ratio": missing_ratio,
        "smells": smells,
        "windows": windows,
        "parse_failed": False,
        "parse_error": None,
    }


def _detect_duplicates(
    file_windows: Dict[str, List[Tuple[str, int, int]]],
) -> Tuple[Dict[str, List[Dict[str, Any]]], int]:
    """
    Group identical 6-line normalized window hashes across the repository.
    Returns (smells_by_file, duplicate_cluster_count).
    """
    hash_locations: Dict[str, List[Tuple[str, int, int]]] = defaultdict(list)
    for rel_str, windows in file_windows.items():
        for digest, start_ln, end_ln in windows:
            hash_locations[digest].append((rel_str, start_ln, end_ln))

    # Keep hashes occurring >= 2 times with distinct (non-overlapping) locations
    duplicate_clusters = 0
    per_file_matches: Dict[str, List[Tuple[str, int, int, str]]] = defaultdict(list)

    for digest, locs in hash_locations.items():
        if len(locs) < 2:
            continue
        # Filter overlapping windows within the same file
        distinct_locs: List[Tuple[str, int, int]] = []
        for rel_str, s_ln, e_ln in locs:
            overlaps = any(
                f == rel_str and abs(s_ln - os_ln) < DUPLICATE_WINDOW_LINES
                for f, os_ln, _ in distinct_locs
            )
            if not overlaps:
                distinct_locs.append((rel_str, s_ln, e_ln))

        if len(distinct_locs) < 2:
            continue

        duplicate_clusters += 1
        for idx, (rel_str, s_ln, e_ln) in enumerate(distinct_locs):
            peers = [
                f"{pf}:{ps}-{pe}"
                for j, (pf, ps, pe) in enumerate(distinct_locs)
                if j != idx
            ]
            peer_preview = ", ".join(peers[:3]) + ("..." if len(peers) > 3 else "")
            per_file_matches[rel_str].append((digest, s_ln, e_ln, peer_preview))

    smells_by_file: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for rel_str, matches in per_file_matches.items():
        # Coalesce consecutive overlapping duplicate windows in the same file into regions
        matches.sort(key=lambda m: (m[1], m[2]))
        merged_regions: List[Dict[str, Any]] = []
        for digest, s_ln, e_ln, peer_preview in matches:
            if merged_regions and s_ln <= merged_regions[-1]["end_line"] + 1:
                merged_regions[-1]["end_line"] = max(merged_regions[-1]["end_line"], e_ln)
                merged_regions[-1]["window_count"] += 1
            else:
                merged_regions.append(
                    {
                        "digest": digest,
                        "start_line": s_ln,
                        "end_line": e_ln,
                        "window_count": 1,
                        "peer_preview": peer_preview,
                    }
                )

        for reg in merged_regions:
            span = reg["end_line"] - reg["start_line"] + 1
            sev = "High" if span >= 18 else "Medium"
            smells_by_file[rel_str].append(
                {
                    "type": "duplicate_code",
                    "severity": sev,
                    "file": rel_str,
                    "line": reg["start_line"],
                    "end_line": reg["end_line"],
                    "symbol": None,
                    "value": reg["digest"],
                    "threshold": DUPLICATE_WINDOW_LINES,
                    "reason": (
                        f"Normalized {DUPLICATE_WINDOW_LINES}-line code window(s) at lines "
                        f"{reg['start_line']}-{reg['end_line']} match {reg['peer_preview']}."
                    ),
                }
            )

    return smells_by_file, duplicate_clusters


def compute_repo_quality(
    repo_path: Path,
    python_files: List[Path],
    metrics: List[Dict[str, Any]],
    circular_dependencies: Optional[List[List[str]]] = None,
    repo_id: str = "",
    output_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """
    Compute code quality smells and rule-based technical debt indicators across all Python files.
    Optionally writes output_dir/quality.json.
    """
    metrics_by_file = {m["file"]: m for m in metrics}
    circular_components = circular_dependencies or []
    cycles_by_file: Dict[str, List[List[str]]] = defaultdict(list)
    for comp in circular_components:
        for f in comp:
            cycles_by_file[f].append(comp)

    per_file_raw: List[Dict[str, Any]] = []
    file_windows: Dict[str, List[Tuple[str, int, int]]] = {}

    for rel_p in sorted(python_files, key=lambda p: p.as_posix()):
        rel_str = rel_p.as_posix()
        full_p = repo_path / rel_p
        m = metrics_by_file.get(rel_str, {})
        res = _collect_ast_smells_for_file(full_p, rel_str, m)
        per_file_raw.append(res)
        if res["windows"]:
            file_windows[rel_str] = res["windows"]

    duplicate_smells, duplicate_clusters = _detect_duplicates(file_windows)

    total_smells = 0
    files_with_smells = 0
    global_sev_counts = {"High": 0, "Medium": 0, "Low": 0}
    smell_type_counts: Dict[str, int] = defaultdict(int)
    file_entries: List[Dict[str, Any]] = []

    for item in per_file_raw:
        rel_str = item["file"]
        smells = list(item["smells"])

        # Add circular dependency smells (from graph module)
        for comp in cycles_by_file.get(rel_str, []):
            peers = [c for c in comp if c != rel_str]
            peer_text = ", ".join(peers[:4]) + ("..." if len(peers) > 4 else "")
            smells.append(
                {
                    "type": "circular_dependency",
                    "severity": "High",
                    "file": rel_str,
                    "line": 1,
                    "end_line": item["loc"] or 1,
                    "symbol": None,
                    "value": len(comp),
                    "threshold": 2,
                    "reason": (
                        f"Participates in a {len(comp)}-file circular import cycle with {peer_text}."
                    ),
                }
            )

        # Add duplicate code smells
        smells.extend(duplicate_smells.get(rel_str, []))

        sev_counts = {"High": 0, "Medium": 0, "Low": 0}
        raw_points = item["missing_docstring_ratio"] * 10.0
        for s in smells:
            sev = s.get("severity", "Low")
            sev_counts[sev] = sev_counts.get(sev, 0) + 1
            global_sev_counts[sev] = global_sev_counts.get(sev, 0) + 1
            smell_type_counts[s["type"]] += 1
            raw_points += SEVERITY_WEIGHTS.get(sev, 4.0)

        tech_debt_score = round(min(100.0, raw_points), 2)
        if tech_debt_score >= 55.0:
            debt_level = "High"
        elif tech_debt_score >= 25.0:
            debt_level = "Medium"
        else:
            debt_level = "Low"

        if smells:
            files_with_smells += 1
        total_smells += len(smells)

        file_entries.append(
            {
                "file": rel_str,
                "loc": item["loc"],
                "cc_max": item["cc_max"],
                "documentable_items": item["documentable_items"],
                "missing_docstrings": item["missing_docstrings"],
                "missing_docstring_ratio": item["missing_docstring_ratio"],
                "smell_count": len(smells),
                "severity_counts": sev_counts,
                "tech_debt_score": tech_debt_score,
                "tech_debt_level": debt_level,
                "smells": smells,
            }
        )

    file_entries.sort(key=lambda x: (-x["tech_debt_score"], -x["smell_count"], x["file"]))

    total_files = len(file_entries)
    avg_debt = (
        round(sum(f["tech_debt_score"] for f in file_entries) / total_files, 2)
        if total_files
        else 0.0
    )
    avg_missing_doc = (
        round(sum(f["missing_docstring_ratio"] for f in file_entries) / total_files, 4)
        if total_files
        else 0.0
    )

    payload: Dict[str, Any] = {
        "repo_id": repo_id,
        "scoring_formula": SCORING_FORMULA_DOC,
        "summary": {
            "total_files": total_files,
            "files_with_smells": files_with_smells,
            "total_smells": total_smells,
            "severity_counts": global_sev_counts,
            "smell_type_counts": dict(sorted(smell_type_counts.items())),
            "avg_tech_debt_score": avg_debt,
            "avg_missing_docstring_ratio": avg_missing_doc,
            "duplicate_clusters": duplicate_clusters,
        },
        "files": file_entries,
    }

    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "quality.json").write_text(
            json.dumps(payload, indent=2), encoding="utf-8"
        )

    return payload
