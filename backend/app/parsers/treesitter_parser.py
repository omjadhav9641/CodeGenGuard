from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from tree_sitter import Language, Node, Parser
import tree_sitter_go
import tree_sitter_java
import tree_sitter_javascript
import tree_sitter_python
import tree_sitter_typescript

try:
    from backend.app.parsers.interfaces import CodeParser
    from backend.app.rag.safety import redact_secrets, truncate_text
except ImportError:
    from app.parsers.interfaces import CodeParser
    from app.rag.safety import redact_secrets, truncate_text


_EXT_TO_GRAMMAR: Dict[str, Tuple[str, str]] = {
    ".py": ("python", "python"),
    ".js": ("javascript", "javascript"),
    ".jsx": ("javascript", "javascript"),
    ".mjs": ("javascript", "javascript"),
    ".cjs": ("javascript", "javascript"),
    ".ts": ("typescript", "typescript"),
    ".tsx": ("tsx", "typescript"),
    ".java": ("java", "java"),
    ".go": ("go", "go"),
}

_LANGUAGE_OBJECTS: Optional[Dict[str, Language]] = None


def _get_languages() -> Dict[str, Language]:
    global _LANGUAGE_OBJECTS
    if _LANGUAGE_OBJECTS is None:
        _LANGUAGE_OBJECTS = {
            "python": Language(tree_sitter_python.language()),
            "javascript": Language(tree_sitter_javascript.language()),
            "typescript": Language(tree_sitter_typescript.language_typescript()),
            "tsx": Language(tree_sitter_typescript.language_tsx()),
            "java": Language(tree_sitter_java.language()),
            "go": Language(tree_sitter_go.language()),
        }
    return _LANGUAGE_OBJECTS


_FUNCTION_NODE_TYPES = {
    "function_definition",
    "function_declaration",
    "method_declaration",
    "method_definition",
    "generator_function_declaration",
    "constructor_declaration",
    "arrow_function",
    "function_expression",
    "func_literal",
}

_CLASS_NODE_TYPES = {
    "class_definition",
    "class_declaration",
    "interface_declaration",
    "enum_declaration",
    "type_declaration",
}

_BRANCH_NODE_TYPES = {
    "if_statement",
    "elif_clause",
    "for_statement",
    "for_in_statement",
    "for_range_clause",
    "while_statement",
    "do_statement",
    "except_clause",
    "catch_clause",
    "conditional_expression",
    "ternary_expression",
    "switch_case",
    "expression_case",
    "type_case",
    "case_clause",
    "if_clause",
}


def _node_text(node: Optional[Node], src_bytes: bytes) -> str:
    if node is None:
        return ""
    return src_bytes[node.start_byte : node.end_byte].decode("utf-8", errors="replace")


def _strip_quotes(text: str) -> str:
    s = text.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ('"', "'", "`"):
        return s[1:-1]
    return s


def _iter_tree(root: Node):
    stack = [root]
    while stack:
        node = stack.pop()
        yield node
        for child in reversed(node.children):
            stack.append(child)


def _compute_cyclomatic_complexity(fn_node: Node, src_bytes: bytes) -> int:
    """Compute McCabe-style cyclomatic complexity for a Tree-sitter subtree."""
    complexity = 1
    stack = list(fn_node.children)
    while stack:
        n = stack.pop()
        # Do not double-count nested inner function definitions
        if n.type in _FUNCTION_NODE_TYPES and n is not fn_node:
            continue
        if n.type in _BRANCH_NODE_TYPES:
            complexity += 1
        elif n.type == "boolean_operator":
            complexity += 1
        elif n.type == "binary_expression":
            op = n.child_by_field_name("operator")
            if op is not None and _node_text(op, src_bytes) in ("&&", "||"):
                complexity += 1
        for child in n.children:
            stack.append(child)
    return complexity


def _count_params(fn_node: Node) -> int:
    params_node = (
        fn_node.child_by_field_name("parameters")
        or fn_node.child_by_field_name("parameter")
    )
    if params_node is None:
        return 0
    if params_node.type == "identifier":
        return 1
    skip_types = {"(", ")", ",", ":", "comment"}
    return sum(1 for c in params_node.children if c.type not in skip_types)


def _infer_function_name(fn_node: Node, src_bytes: bytes) -> Optional[str]:
    name_node = fn_node.child_by_field_name("name")
    if name_node is not None:
        return _node_text(name_node, src_bytes)

    parent = fn_node.parent
    if parent is not None:
        if parent.type == "variable_declarator":
            id_node = parent.child_by_field_name("name")
            if id_node is not None:
                return _node_text(id_node, src_bytes)
        elif parent.type in ("pair", "assignment_expression", "public_field_definition", "field_definition"):
            left = parent.child_by_field_name("key") or parent.child_by_field_name("left") or parent.child_by_field_name("property")
            if left is not None:
                return _node_text(left, src_bytes)
    return None


def _extract_python_imports(root: Node, src_bytes: bytes) -> Tuple[List[Dict[str, Any]], int]:
    imports: List[Dict[str, Any]] = []
    count = 0
    for node in _iter_tree(root):
        if node.type == "import_statement":
            names: List[str] = []
            for child in node.children:
                if child.type == "dotted_name":
                    names.append(_node_text(child, src_bytes))
                elif child.type == "aliased_import":
                    dn = child.child_by_field_name("name")
                    if dn is not None:
                        names.append(_node_text(dn, src_bytes))
            count += len(names)
            for nm in names:
                imports.append({"kind": "import", "module": nm, "names": [nm], "level": 0})
        elif node.type == "import_from_statement":
            module = ""
            level = 0
            imported_names: List[str] = []
            seen_import_kw = False
            for child in node.children:
                if child.type == "import":
                    seen_import_kw = True
                    continue
                if not seen_import_kw:
                    if child.type == "relative_import":
                        for sub in child.children:
                            if sub.type == "import_prefix":
                                level = len(_node_text(sub, src_bytes).strip())
                            elif sub.type == "dotted_name":
                                module = _node_text(sub, src_bytes)
                    elif child.type == "dotted_name":
                        module = _node_text(child, src_bytes)
                else:
                    if child.type == "dotted_name":
                        imported_names.append(_node_text(child, src_bytes))
                    elif child.type == "aliased_import":
                        dn = child.child_by_field_name("name")
                        if dn is not None:
                            imported_names.append(_node_text(dn, src_bytes))
                    elif child.type == "wildcard_import":
                        imported_names.append("*")
            count += len(imported_names) or 1
            imports.append(
                {
                    "kind": "import_from",
                    "module": module,
                    "names": imported_names,
                    "level": level,
                }
            )
    return imports, count


def _extract_js_ts_imports(root: Node, src_bytes: bytes) -> Tuple[List[Dict[str, Any]], int]:
    imports: List[Dict[str, Any]] = []
    for node in _iter_tree(root):
        if node.type in ("import_statement", "export_statement"):
            src_node = node.child_by_field_name("source")
            if src_node is not None:
                mod = _strip_quotes(_node_text(src_node, src_bytes))
                if mod:
                    imports.append({"kind": "es_import", "module": mod, "names": [], "level": 0})
        elif node.type == "call_expression":
            fn_node = node.child_by_field_name("function")
            if fn_node is not None and _node_text(fn_node, src_bytes) == "require":
                args = node.child_by_field_name("arguments")
                if args is not None:
                    for arg in args.children:
                        if arg.type == "string":
                            mod = _strip_quotes(_node_text(arg, src_bytes))
                            if mod:
                                imports.append({"kind": "require", "module": mod, "names": [], "level": 0})
                            break
    return imports, len(imports)


def _extract_java_imports(root: Node, src_bytes: bytes) -> Tuple[List[Dict[str, Any]], int]:
    imports: List[Dict[str, Any]] = []
    for node in _iter_tree(root):
        if node.type == "import_declaration":
            raw = _node_text(node, src_bytes).replace("import", "", 1).replace("static", "", 1).strip().rstrip(";").strip()
            if raw:
                imports.append({"kind": "java_import", "module": raw, "names": [raw.split(".")[-1]], "level": 0})
    return imports, len(imports)


def _extract_go_imports(root: Node, src_bytes: bytes) -> Tuple[List[Dict[str, Any]], int]:
    imports: List[Dict[str, Any]] = []
    for node in _iter_tree(root):
        if node.type == "import_spec":
            path_node = node.child_by_field_name("path")
            if path_node is not None:
                mod = _strip_quotes(_node_text(path_node, src_bytes))
                if mod:
                    imports.append({"kind": "go_import", "module": mod, "names": [], "level": 0})
        elif node.type == "import_declaration" and not any(c.type in ("import_spec", "import_spec_list") for c in node.children):
            for c in node.children:
                if c.type in ("interpreted_string_literal", "raw_string_literal"):
                    mod = _strip_quotes(_node_text(c, src_bytes))
                    if mod:
                        imports.append({"kind": "go_import", "module": mod, "names": [], "level": 0})
    return imports, len(imports)


class TreeSitterParser(CodeParser):
    """Multi-language source code parser built on Tree-sitter grammars."""

    def supported_extensions(self) -> Tuple[str, ...]:
        return tuple(_EXT_TO_GRAMMAR.keys())

    def parse_file(self, file_path: Path, rel_path: str) -> Dict[str, Any]:
        ext = file_path.suffix.lower()
        grammar_key, lang_label = _EXT_TO_GRAMMAR.get(ext, ("python", "unknown"))

        result: Dict[str, Any] = {
            "file": rel_path.replace("\\", "/"),
            "language": lang_label,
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
            try:
                content = file_path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                content = file_path.read_text(encoding="latin-1", errors="replace")

            lines = content.splitlines()
            loc = len(lines)
            result["loc"] = loc
            if loc == 0:
                return result

            src_bytes = content.encode("utf-8", errors="replace")
            lang_obj = _get_languages()[grammar_key]
            parser = Parser(lang_obj)
            tree = parser.parse(src_bytes)
            root = tree.root_node

            functions: List[Dict[str, Any]] = []
            classes: List[Dict[str, Any]] = []

            for node in _iter_tree(root):
                if node.type in _CLASS_NODE_TYPES:
                    name_node = node.child_by_field_name("name")
                    cls_name = _node_text(name_node, src_bytes) if name_node else ""
                    if node.type == "type_declaration" and not cls_name:
                        for c in node.children:
                            if c.type == "type_spec":
                                id_n = c.child_by_field_name("name")
                                if id_n is not None:
                                    cls_name = _node_text(id_n, src_bytes)
                                    break
                    if cls_name:
                        classes.append(
                            {
                                "name": cls_name,
                                "start_line": node.start_point[0] + 1,
                                "end_line": node.end_point[0] + 1,
                            }
                        )
                elif node.type in _FUNCTION_NODE_TYPES:
                    fn_name = _infer_function_name(node, src_bytes)
                    # Count anonymous callbacks only if complexity >= 2 or named/assigned
                    if fn_name or node.type not in ("arrow_function", "function_expression", "func_literal"):
                        functions.append(
                            {
                                "name": fn_name or "<anonymous>",
                                "start_line": node.start_point[0] + 1,
                                "end_line": node.end_point[0] + 1,
                                "complexity": _compute_cyclomatic_complexity(node, src_bytes),
                                "params": _count_params(node),
                            }
                        )

            if grammar_key == "python":
                imports, num_imports = _extract_python_imports(root, src_bytes)
            elif grammar_key in ("javascript", "typescript", "tsx"):
                imports, num_imports = _extract_js_ts_imports(root, src_bytes)
            elif grammar_key == "java":
                imports, num_imports = _extract_java_imports(root, src_bytes)
            elif grammar_key == "go":
                imports, num_imports = _extract_go_imports(root, src_bytes)
            else:
                imports, num_imports = [], 0

            functions.sort(key=lambda f: (f["start_line"], f["name"]))
            classes.sort(key=lambda c: (c["start_line"], c["name"]))

            result["num_functions"] = len(functions)
            result["num_classes"] = len(classes)
            result["num_imports"] = num_imports
            result["functions"] = functions
            result["classes"] = classes
            result["imports"] = imports

            if functions:
                ccs = [f["complexity"] for f in functions]
                result["cc_avg"] = round(sum(ccs) / len(ccs), 2)
                result["cc_max"] = max(ccs)
            else:
                file_cc = _compute_cyclomatic_complexity(root, src_bytes)
                result["cc_avg"] = float(file_cc)
                result["cc_max"] = int(file_cc)

            if root.has_error:
                result["parse_failed"] = True
                result["error"] = f"Tree-sitter reported syntax errors in {rel_path}"

        except Exception as e:
            result["parse_failed"] = True
            result["error"] = f"{type(e).__name__}: {str(e)}"

        return result

    def extract_chunks(self, file_path: Path, rel_path: str) -> List[Dict[str, Any]]:
        try:
            content = file_path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            content = file_path.read_text(encoding="latin-1", errors="replace")

        lines = content.splitlines()
        if not lines:
            return []

        parsed = self.parse_file(file_path, rel_path)
        chunks: List[Dict[str, Any]] = []

        def _slice(start_ln: int, end_ln: int) -> str:
            return "\n".join(lines[max(1, start_ln) - 1 : min(len(lines), end_ln)])

        for cls in parsed["classes"]:
            snippet = _slice(cls["start_line"], cls["end_line"])
            chunks.append(
                {
                    "file": rel_path,
                    "lines": f"{cls['start_line']}-{cls['end_line']}",
                    "type": "code_class",
                    "symbol": cls["name"],
                    "text": (
                        f"# {parsed['language'].title()} Class {cls['name']} in {rel_path} "
                        f"(lines {cls['start_line']}-{cls['end_line']})\n"
                        + truncate_text(redact_secrets(snippet))
                    ),
                }
            )

        for fn in parsed["functions"]:
            snippet = _slice(fn["start_line"], fn["end_line"])
            chunks.append(
                {
                    "file": rel_path,
                    "lines": f"{fn['start_line']}-{fn['end_line']}",
                    "type": "code_function",
                    "symbol": fn["name"],
                    "text": (
                        f"# {parsed['language'].title()} Function {fn['name']} in {rel_path} "
                        f"(lines {fn['start_line']}-{fn['end_line']})\n"
                        + truncate_text(redact_secrets(snippet))
                    ),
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
                    "text": (
                        f"# {parsed['language'].title()} Module {rel_path} "
                        f"(lines 1-{min(len(lines), 120)})\n"
                        + truncate_text(redact_secrets(snippet))
                    ),
                }
            )

        return chunks
