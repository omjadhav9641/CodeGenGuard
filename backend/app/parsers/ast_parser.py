import ast
from pathlib import Path
from typing import Any, Dict, List, Tuple

import radon.complexity as cc
from radon.visitors import Function

try:
    from backend.app.parsers.interfaces import CodeParser
    from backend.app.rag.safety import redact_secrets, truncate_text
except ImportError:
    from app.parsers.interfaces import CodeParser
    from app.rag.safety import redact_secrets, truncate_text


def _read_text_safe(file_path: Path) -> str:
    try:
        return file_path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return file_path.read_text(encoding="latin-1", errors="replace")


def _count_py_params(node: ast.AST) -> int:
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return 0
    args = node.args
    total = (
        len(args.posonlyargs)
        + len(args.args)
        + len(args.kwonlyargs)
        + (1 if args.vararg else 0)
        + (1 if args.kwarg else 0)
    )
    return total


class PythonAstParser(CodeParser):
    """Legacy Python parser built on stdlib `ast` + `radon`."""

    def supported_extensions(self) -> Tuple[str, ...]:
        return (".py",)

    def parse_file(self, file_path: Path, rel_path: str) -> Dict[str, Any]:
        result: Dict[str, Any] = {
            "file": rel_path.replace("\\", "/"),
            "language": "python",
            "loc": 0,
            "num_functions": 0,
            "num_classes": 0,
            "num_imports": 0,
            "cc_avg": 0.0,
            "cc_max": 0,
            "functions": [],
            "classes": [],
            "imports": [],
            "parse_failed": False,
            "error": None,
        }

        try:
            content = _read_text_safe(file_path)
            lines = content.splitlines()
            loc = len(lines)
            result["loc"] = loc
            if loc == 0:
                return result

            tree = ast.parse(content, filename=str(file_path))

            func_cc_map: Dict[Tuple[str, int], int] = {}
            visitor = None
            try:
                visitor = cc.ComplexityVisitor.from_code(content)
                for b in visitor.blocks:
                    if isinstance(b, Function):
                        func_cc_map[(b.name, b.lineno)] = int(b.complexity)
            except Exception:
                visitor = None

            functions: List[Dict[str, Any]] = []
            classes: List[Dict[str, Any]] = []
            imports: List[Dict[str, Any]] = []
            num_imports = 0

            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    end_ln = getattr(node, "end_lineno", node.lineno) or node.lineno
                    functions.append(
                        {
                            "name": node.name,
                            "start_line": node.lineno,
                            "end_line": end_ln,
                            "complexity": func_cc_map.get((node.name, node.lineno), 1),
                            "params": _count_py_params(node),
                        }
                    )
                elif isinstance(node, ast.ClassDef):
                    end_ln = getattr(node, "end_lineno", node.lineno) or node.lineno
                    classes.append(
                        {
                            "name": node.name,
                            "start_line": node.lineno,
                            "end_line": end_ln,
                        }
                    )
                elif isinstance(node, ast.Import):
                    num_imports += len(node.names)
                    for alias in node.names:
                        imports.append(
                            {
                                "kind": "import",
                                "module": alias.name,
                                "names": [alias.name],
                                "level": 0,
                            }
                        )
                elif isinstance(node, ast.ImportFrom):
                    num_imports += len(node.names)
                    imports.append(
                        {
                            "kind": "import_from",
                            "module": node.module or "",
                            "names": [alias.name for alias in node.names],
                            "level": int(node.level or 0),
                        }
                    )

            functions.sort(key=lambda f: (f["start_line"], f["name"]))
            classes.sort(key=lambda c: (c["start_line"], c["name"]))

            result["num_functions"] = len(functions)
            result["num_classes"] = len(classes)
            result["num_imports"] = num_imports
            result["functions"] = functions
            result["classes"] = classes
            result["imports"] = imports

            if visitor is not None:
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
                    top_cc = max(visitor.complexity, 1) if loc > 0 else 0
                    result["cc_avg"] = float(top_cc)
                    result["cc_max"] = top_cc
            else:
                result["cc_avg"] = 1.0 if loc > 0 else 0.0
                result["cc_max"] = 1 if loc > 0 else 0

        except Exception as e:
            result["parse_failed"] = True
            result["error"] = f"{type(e).__name__}: {str(e)}"

        return result

    def extract_chunks(self, file_path: Path, rel_path: str) -> List[Dict[str, Any]]:
        content = _read_text_safe(file_path)
        lines = content.splitlines()
        if not lines:
            return []

        chunks: List[Dict[str, Any]] = []
        try:
            tree = ast.parse(content, filename=str(file_path))
        except Exception:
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

        def _slice(start_ln: int, end_ln: int) -> str:
            return "\n".join(lines[max(1, start_ln) - 1 : min(len(lines), end_ln)])

        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                end_ln = getattr(node, "end_lineno", node.lineno) or node.lineno
                cls_text = _slice(node.lineno, end_ln)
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
                if (end_ln - node.lineno + 1) > 60:
                    for child in node.body:
                        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            m_end = getattr(child, "end_lineno", child.lineno) or child.lineno
                            m_text = _slice(child.lineno, m_end)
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
                fn_text = _slice(node.lineno, end_ln)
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
