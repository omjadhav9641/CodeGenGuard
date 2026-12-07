import json
from pathlib import Path
from fastapi.testclient import TestClient

from backend.app.main import app, DATA_DIR
from backend.app.quality import compute_repo_quality


def test_quality_detects_all_smells_and_saves_json(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()

    # 1. Long function (>50 lines), too many params (>5), deep nesting (>4), missing docstrings
    long_body = "\n".join(f"    x += {i}" for i in range(55))
    deep_and_long = (
        "def messy(a, b, c, d, e, f):\n"
        "    x = 0\n"
        f"{long_body}\n"
        "    if a:\n"
        "        for i in range(2):\n"
        "            while b:\n"
        "                with c:\n"
        "                    try:\n"
        "                        x += 1\n"
        "                    except Exception:\n"
        "                        pass\n"
        "    return x\n"
    )

    # Duplicate 6-line normalized window across two files
    dup_block = (
        "def shared_helper(val):\n"
        "    step1 = val + 1\n"
        "    step2 = step1 * 2\n"
        "    step3 = step2 - 3\n"
        "    step4 = step3 // 2\n"
        "    return step4 + 7\n"
    )

    (repo / "alpha.py").write_text(deep_and_long + "\n" + dup_block, encoding="utf-8")

    # 2. Large class (>20 methods) + elif chain (should NOT count as depth > 4)
    methods = "\n".join(
        f"    def m{i}(self):\n        \"\"\"Doc.\"\"\"\n        return {i}\n"
        for i in range(22)
    )
    elif_chain = (
        "def branchy(v):\n"
        '    """Doc."""\n'
        "    if v == 1:\n"
        "        return 1\n"
        "    elif v == 2:\n"
        "        return 2\n"
        "    elif v == 3:\n"
        "        return 3\n"
        "    elif v == 4:\n"
        "        return 4\n"
        "    elif v == 5:\n"
        "        return 5\n"
        "    else:\n"
        "        return 0\n"
    )
    (repo / "beta.py").write_text(
        '"""Module doc."""\n\nclass HugeClass:\n    """Class doc."""\n'
        + methods
        + "\n"
        + elif_chain
        + "\n"
        + dup_block,
        encoding="utf-8",
    )

    py_files = [Path("alpha.py"), Path("beta.py")]
    metrics = [
        {"file": "alpha.py", "loc": 75, "cc_max": 14, "cc_avg": 7.0},
        {"file": "beta.py", "loc": 90, "cc_max": 6, "cc_avg": 2.0},
    ]
    out_dir = tmp_path / "out"

    result = compute_repo_quality(
        repo,
        py_files,
        metrics=metrics,
        circular_dependencies=[["alpha.py", "beta.py"]],
        repo_id="test_repo",
        output_dir=out_dir,
    )

    assert (out_dir / "quality.json").exists()
    loaded = json.loads((out_dir / "quality.json").read_text(encoding="utf-8"))
    assert loaded["summary"]["total_files"] == 2
    assert loaded["summary"]["duplicate_clusters"] >= 1

    by_file = {f["file"]: f for f in result["files"]}
    alpha_types = {s["type"] for s in by_file["alpha.py"]["smells"]}
    assert "long_function" in alpha_types
    assert "too_many_parameters" in alpha_types
    assert "deep_nesting" in alpha_types
    assert "high_complexity" in alpha_types
    assert "circular_dependency" in alpha_types
    assert "duplicate_code" in alpha_types
    assert "missing_docstrings" in alpha_types
    assert by_file["alpha.py"]["tech_debt_score"] > 0

    beta_types = {s["type"] for s in by_file["beta.py"]["smells"]}
    assert "large_class" in beta_types
    assert "circular_dependency" in beta_types
    assert "duplicate_code" in beta_types
    # elif chain in beta.py must NOT trigger deep_nesting
    assert "deep_nesting" not in beta_types


def test_quality_endpoint_on_existing_repo():
    client = TestClient(app)
    click_dir = DATA_DIR / "pallets_click"
    if (click_dir / "metrics.json").exists() and (click_dir / "graph.json").exists():
        res = client.get("/repos/pallets_click/quality")
        assert res.status_code == 200
        data = res.json()
        assert data["repo_id"] == "pallets_click"
        assert "scoring_formula" in data
        assert "summary" in data
        assert len(data["files"]) > 0
        assert (click_dir / "quality.json").exists()


def test_quality_endpoint_missing_repo():
    client = TestClient(app)
    res = client.get("/repos/non_existent_repo_99999/quality")
    assert res.status_code == 404
