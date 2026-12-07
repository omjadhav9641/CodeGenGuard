from typing import Optional

try:
    from backend.app.config import get_parser_backend
    from backend.app.parsers.ast_parser import PythonAstParser
    from backend.app.parsers.interfaces import CodeParser
    from backend.app.parsers.treesitter_parser import TreeSitterParser
except ImportError:
    from app.config import get_parser_backend
    from app.parsers.ast_parser import PythonAstParser
    from app.parsers.interfaces import CodeParser
    from app.parsers.treesitter_parser import TreeSitterParser


def get_parser(backend: Optional[str] = None) -> CodeParser:
    selected = (backend or get_parser_backend()).strip().lower()
    if selected == "ast":
        return PythonAstParser()
    if selected == "treesitter":
        return TreeSitterParser()
    raise ValueError(f"Unsupported PARSER='{selected}'. Valid options: ast, treesitter.")


__all__ = [
    "CodeParser",
    "PythonAstParser",
    "TreeSitterParser",
    "get_parser",
]
