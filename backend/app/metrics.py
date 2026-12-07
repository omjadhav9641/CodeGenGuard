import ast
import json
from pathlib import Path
from typing import Dict, List, Any, Optional

import radon.complexity as cc
from radon.visitors import Function


def analyze_file_metrics(file_path: Path, rel_path: str) -> Dict[str, Any]:
    """
    Compute code metrics for a single Python file:
    - LOC (total lines)
    - number of functions (including async and methods)
    - number of classes
    - cyclomatic complexity via radon (avg and max)
    - number of imports (total imported items)
    - parse_failed flag and error description if syntax/decode error occurs.
    """
    result: Dict[str, Any] = {
        "file": rel_path.replace("\\", "/"),
        "loc": 0,
        "num_functions": 0,
        "num_classes": 0,
        "num_imports": 0,
        "cc_avg": 0.0,
        "cc_max": 0,
        "parse_failed": False,
        "error": None,
    }

    try:
        # Try UTF-8 first, fallback to latin-1
        try:
            content = file_path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            content = file_path.read_text(encoding="latin-1", errors="replace")

        lines = content.splitlines()
        loc = len(lines)
        result["loc"] = loc

        if loc == 0:
            return result

        # AST parsing for structure & imports
        tree = ast.parse(content, filename=str(file_path))

        num_funcs = 0
        num_classes = 0
        num_imports = 0

        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                num_funcs += 1
            elif isinstance(node, ast.ClassDef):
                num_classes += 1
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                # Count total names imported
                num_imports += len(node.names)

        result["num_functions"] = num_funcs
        result["num_classes"] = num_classes
        result["num_imports"] = num_imports

        # Radon cyclomatic complexity
        try:
            visitor = cc.ComplexityVisitor.from_code(content)
            func_blocks = [b for b in visitor.blocks if isinstance(b, Function)]

            if func_blocks:
                complexities = [b.complexity for b in func_blocks]
                result["cc_avg"] = round(sum(complexities) / len(complexities), 2)
                result["cc_max"] = max(complexities)
            elif visitor.classes:
                complexities = [c.real_complexity for c in visitor.classes]
                result["cc_avg"] = round(sum(complexities) / len(complexities), 2)
                result["cc_max"] = max(complexities)
            else:
                # Top level code without functions/classes
                top_cc = max(visitor.complexity, 1) if loc > 0 else 0
                result["cc_avg"] = float(top_cc)
                result["cc_max"] = top_cc
        except Exception:
            # Fallback if radon visitor encountered an issue
            result["cc_avg"] = 1.0 if loc > 0 else 0.0
            result["cc_max"] = 1 if loc > 0 else 0

    except Exception as e:
        result["parse_failed"] = True
        result["error"] = f"{type(e).__name__}: {str(e)}"

    return result


def compute_repo_metrics(
    repo_path: Path,
    python_files: List[Path],
    output_dir: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    """
    Compute metrics for all python files in repo_path concurrently and optionally save to output_dir/metrics.json.
    """
    import os
    from concurrent.futures import ThreadPoolExecutor

    def _process_one(rel_p: Path) -> Dict[str, Any]:
        full_p = repo_path / rel_p
        rel_str = rel_p.as_posix()
        return analyze_file_metrics(full_p, rel_str)

    # Use multi-threaded worker pool for fast concurrent parsing
    workers = min(16, (os.cpu_count() or 4) * 2)
    with ThreadPoolExecutor(max_workers=workers) as executor:
        metrics_list = list(executor.map(_process_one, python_files))

    # Keep deterministic sorted order by file path
    metrics_list.sort(key=lambda m: m["file"])

    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)
        out_file = output_dir / "metrics.json"
        with open(out_file, "w", encoding="utf-8") as f:
            json.dump(metrics_list, f, indent=2)

    return metrics_list
