import os
import json
import subprocess
import pytest
from pathlib import Path

from backend.app.ingest import (
    clone_or_locate_repo,
    find_python_files,
    sanitize_repo_id,
    _is_ssl_backend_error,
)
from backend.app.metrics import analyze_file_metrics, compute_repo_metrics


def test_sanitize_repo_id():
    assert sanitize_repo_id("https://github.com/pallets/click.git") == "pallets_click"
    assert sanitize_repo_id("git@github.com:pallets/click.git") == "pallets_click"
    assert sanitize_repo_id("/local/path/to/my-repo") == "my-repo"


def test_find_python_files_skips(tmp_path):
    # Setup test folder structure
    (tmp_path / "valid.py").write_text("print('hello')", encoding="utf-8")
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "module.py").write_text("x = 1", encoding="utf-8")

    # Skipped folders
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "ignored.py").write_text("x = 1", encoding="utf-8")
    (tmp_path / "venv").mkdir()
    (tmp_path / "venv" / "ignored.py").write_text("x = 1", encoding="utf-8")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "ignored.py").write_text("x = 1", encoding="utf-8")
    (tmp_path / "__pycache__").mkdir()
    (tmp_path / "__pycache__" / "ignored.py").write_text("x = 1", encoding="utf-8")

    # Tests data folder > 1MB
    test_data = tmp_path / "tests" / "data"
    test_data.mkdir(parents=True)
    big_file = test_data / "huge.py"
    # write 1.1MB
    big_file.write_bytes(b"#" * (1024 * 1024 + 100))

    files = find_python_files(tmp_path)
    file_strs = [p.as_posix() for p in files]

    assert "valid.py" in file_strs
    assert "pkg/module.py" in file_strs
    assert not any(".git" in s for s in file_strs)
    assert not any("venv" in s for s in file_strs)
    assert not any("node_modules" in s for s in file_strs)
    assert not any("__pycache__" in s for s in file_strs)
    assert not any("huge.py" in s for s in file_strs)


def test_analyze_file_metrics_normal(tmp_path):
    code = '''import os
from math import sqrt, pi

def helper(a):
    if a > 0:
        return a
    elif a < 0:
        return -a
    return 0

class Calculator:
    def add(self, x, y):
        return x + y
'''
    f = tmp_path / "calc.py"
    f.write_text(code, encoding="utf-8")

    m = analyze_file_metrics(f, "calc.py")
    assert m["parse_failed"] is False
    assert m["loc"] > 10
    assert m["num_functions"] == 2  # helper, add
    assert m["num_classes"] == 1    # Calculator
    assert m["num_imports"] == 3    # os, sqrt, pi
    assert m["cc_max"] >= 3         # helper has branches
    assert m["cc_avg"] > 0


def test_analyze_file_metrics_syntax_error(tmp_path):
    code = "def broken(:\n    pass\n"
    f = tmp_path / "bad.py"
    f.write_text(code, encoding="utf-8")

    m = analyze_file_metrics(f, "bad.py")
    assert m["parse_failed"] is True
    assert m["error"] is not None
    assert "SyntaxError" in m["error"]


def test_compute_repo_metrics_output_file(tmp_path):
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    (repo_dir / "a.py").write_text("x = 1", encoding="utf-8")
    (repo_dir / "b.py").write_text("def f(): pass", encoding="utf-8")

    out_dir = tmp_path / "out"
    py_files = find_python_files(repo_dir)
    metrics = compute_repo_metrics(repo_dir, py_files, output_dir=out_dir)

    assert len(metrics) == 2
    metrics_file = out_dir / "metrics.json"
    assert metrics_file.exists()
    loaded = json.loads(metrics_file.read_text(encoding="utf-8"))
    assert len(loaded) == 2


def test_is_ssl_backend_error():
    assert _is_ssl_backend_error("fatal: schannel: SEC_E_UNTRUSTED_ROOT (0x80090325)")
    assert _is_ssl_backend_error("SSL certificate problem: unable to get local issuer certificate")
    assert not _is_ssl_backend_error("fatal: repository 'https://github.com/a/b' not found")


def test_clone_uses_openssl_when_ca_env_set_on_windows(tmp_path, monkeypatch):
    ca_file = tmp_path / "proxy.pem"
    ca_file.write_text("dummy-ca", encoding="utf-8")

    monkeypatch.setattr(os, "name", "nt")
    monkeypatch.setenv("GIT_SSL_CAINFO", str(ca_file))
    monkeypatch.delenv("GIT_SSL_BACKEND", raising=False)

    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs.get("env")))
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    repo_id, _ = clone_or_locate_repo("https://github.com/qxresearch/qxresearch-event-1", tmp_path)
    assert repo_id == "qxresearch_qxresearch-event-1"
    assert len(calls) == 1
    cmd, env = calls[0]
    assert "http.sslBackend=openssl" in cmd
    assert f"http.sslCAInfo={ca_file}" in cmd
    assert env["GIT_TERMINAL_PROMPT"] == "0"


def test_clone_falls_back_to_openssl_on_schannel_error(tmp_path, monkeypatch):
    monkeypatch.setattr(os, "name", "nt")
    for var in ("GIT_SSL_CAINFO", "SSL_CERT_FILE", "CURL_CA_BUNDLE", "GIT_SSL_BACKEND"):
        monkeypatch.delenv(var, raising=False)

    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        if len(calls) == 1:
            return subprocess.CompletedProcess(
                cmd,
                128,
                stdout="",
                stderr="fatal: unable to access '...': schannel: SEC_E_UNTRUSTED_ROOT (0x80090325)",
            )
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    repo_id, _ = clone_or_locate_repo("https://github.com/qxresearch/qxresearch-event-1", tmp_path)
    assert repo_id == "qxresearch_qxresearch-event-1"
    assert len(calls) == 2
    assert "http.sslBackend=openssl" not in calls[0]
    assert "http.sslBackend=openssl" in calls[1]
