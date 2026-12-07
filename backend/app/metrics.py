import json
from pathlib import Path
from typing import Dict, List, Any, Optional

try:
    from backend.app.config import get_parser_backend
    from backend.app.parsers import get_parser
except ImportError:
    from app.config import get_parser_backend
    from app.parsers import get_parser


def analyze_file_metrics(file_path: Path, rel_path: str) -> Dict[str, Any]:
    """
    Compute code metrics for a source file using the configured parser backend
    (ast+radon for PARSER=ast, Tree-sitter for PARSER=treesitter or non-Python files).
    """
    ext = file_path.suffix.lower()
    active_backend = get_parser_backend()
    parser = get_parser(
        backend="treesitter" if (active_backend == "treesitter" or ext != ".py") else "ast"
    )
    parsed = parser.parse_file(file_path, rel_path)
    return {
        "file": parsed["file"],
        "language": parsed.get("language", "python"),
        "loc": parsed["loc"],
        "num_functions": parsed["num_functions"],
        "num_classes": parsed["num_classes"],
        "num_imports": parsed["num_imports"],
        "cc_avg": parsed["cc_avg"],
        "cc_max": parsed["cc_max"],
        "parse_failed": parsed["parse_failed"],
        "error": parsed["error"],
    }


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
