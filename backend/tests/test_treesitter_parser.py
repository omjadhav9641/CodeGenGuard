import pytest

from backend.app.graph import build_dependency_graph
from backend.app.ingest import find_source_files
from backend.app.parsers import PythonAstParser, TreeSitterParser, get_parser
from backend.app.quality import compute_repo_quality


def test_parser_factory_selection(monkeypatch):
    monkeypatch.delenv("PARSER", raising=False)
    p_default = get_parser()
    assert isinstance(p_default, PythonAstParser)
    assert p_default.supported_extensions() == (".py",)

    monkeypatch.setenv("PARSER", "treesitter")
    p_ts = get_parser()
    assert isinstance(p_ts, TreeSitterParser)
    for ext in (".py", ".js", ".ts", ".tsx", ".java", ".go"):
        assert ext in p_ts.supported_extensions()

    monkeypatch.setenv("PARSER", "bad_parser")
    with pytest.raises(ValueError, match="Unsupported PARSER"):
        get_parser()


def test_treesitter_multi_language_parsing(tmp_path):
    parser = TreeSitterParser()

    samples = {
        "app.py": (
            "import os\nfrom pkg import core\n\nclass App:\n    def run(self, x):\n        if x > 0:\n            return x\n        return 0\n",
            "python",
            1,
            1,
            2,
        ),
        "server.js": (
            'const express = require("express");\nconst util = require("./util");\nclass Router { dispatch(req) { if (req && req.url) return 1; return 0; } }\nfunction boot() { return new Router(); }\n',
            "javascript",
            2,
            1,
            2,
        ),
        "service.ts": (
            'import { Repo } from "./repo";\nexport class UserService {\n  find(id: number): boolean {\n    return id > 0 ? true : false;\n  }\n}\n',
            "typescript",
            1,
            1,
            1,
        ),
        "Demo.java": (
            "import java.util.List;\npublic class Demo {\n  public int calc(int a) {\n    if (a > 0) { return a; }\n    return 0;\n  }\n}\n",
            "java",
            1,
            1,
            1,
        ),
        "main.go": (
            'package main\nimport "fmt"\ntype Engine struct{}\nfunc start(n int) int {\n  if n > 0 {\n    fmt.Println(n)\n    return n\n  }\n  return 0\n}\n',
            "go",
            1,
            1,
            1,
        ),
    }

    for fname, (code, expected_lang, min_fn, min_cls, min_imp) in samples.items():
        fpath = tmp_path / fname
        fpath.write_text(code, encoding="utf-8")
        res = parser.parse_file(fpath, fname)
        assert res["parse_failed"] is False, f"{fname} failed: {res['error']}"
        assert res["language"] == expected_lang
        assert res["loc"] > 0
        assert res["num_functions"] >= min_fn
        assert res["num_classes"] >= min_cls
        assert res["num_imports"] >= min_imp
        assert res["cc_max"] >= 2

        chunks = parser.extract_chunks(fpath, fname)
        assert len(chunks) >= 1
        assert all(c["file"] == fname for c in chunks)


def test_treesitter_dependency_graph_js_ts_and_python(tmp_path, monkeypatch):
    monkeypatch.setenv("PARSER", "treesitter")
    src = tmp_path / "src"
    src.mkdir()
    (src / "utils.js").write_text(
        "function formatName(x) { return x ? x.trim() : ''; }\nmodule.exports = { formatName };\n",
        encoding="utf-8",
    )
    (src / "service.ts").write_text(
        'import { formatName } from "./utils";\nexport function run(v: string) { return formatName(v); }\n',
        encoding="utf-8",
    )
    (src / "index.ts").write_text(
        'import { run } from "./service";\nexport function main() { return run("ok"); }\n',
        encoding="utf-8",
    )
    (src / "routes.js").write_text(
        'const svc = require("./service");\nfunction handle() { return svc.run("hi"); }\n',
        encoding="utf-8",
    )

    files = find_source_files(tmp_path)
    rel_strs = [p.as_posix() for p in files]
    assert rel_strs == ["src/index.ts", "src/routes.js", "src/service.ts", "src/utils.js"]

    G, graph_res = build_dependency_graph(tmp_path, files)
    assert G.has_edge("src/index.ts", "src/service.ts")
    assert G.has_edge("src/routes.js", "src/service.ts")
    assert G.has_edge("src/service.ts", "src/utils.js")
    assert graph_res["node_metrics"]["src/service.ts"]["in_degree"] == 2


def test_treesitter_quality_non_python_smells(tmp_path):
    js_file = tmp_path / "complex.js"
    branches = "\n".join(f"  if (a === {i}) return {i};" for i in range(12))
    js_file.write_text(
        f"function overlyComplex(a, b, c, d, e, f, g) {{\n{branches}\n  return 0;\n}}\n",
        encoding="utf-8",
    )
    files = find_source_files(tmp_path, extensions=(".js",))
    parser = TreeSitterParser()
    metrics = [parser.parse_file(js_file, "complex.js")]
    report = compute_repo_quality(tmp_path, files, metrics=metrics, repo_id="js_demo")
    smell_types = {s["type"] for s in report["files"][0]["smells"]}
    assert "too_many_parameters" in smell_types
    assert "complex_function" in smell_types
