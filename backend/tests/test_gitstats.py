import subprocess
from pathlib import Path
import pytest

from backend.app.gitstats import resolve_git_rename, BUG_FIX_PATTERN, analyze_git_history


def test_resolve_git_rename():
    assert resolve_git_rename("click/core.py") == "click/core.py"
    assert resolve_git_rename("src/{old => new}/core.py") == "src/new/core.py"
    assert resolve_git_rename("{old => new}/test.py") == "new/test.py"
    assert resolve_git_rename("foo/{ => bar}/baz.py") == "foo/bar/baz.py"
    assert resolve_git_rename("foo/{bar => }/baz.py") == "foo/baz.py"
    assert resolve_git_rename("old_name.py => new_name.py") == "new_name.py"


def test_bug_fix_pattern():
    assert BUG_FIX_PATTERN.search("Fix issue with parser")
    assert BUG_FIX_PATTERN.search("Fixed crash on start")
    assert BUG_FIX_PATTERN.search("Fixes #123")
    assert BUG_FIX_PATTERN.search("Fixing bug in resolver")
    assert BUG_FIX_PATTERN.search("Critical security patch applied")
    assert BUG_FIX_PATTERN.search("Resolve runtime error")
    # Should NOT match words containing prefix or fixture
    assert not BUG_FIX_PATTERN.search("Add prefix to path")
    assert not BUG_FIX_PATTERN.search("Update fixture test data")


def test_analyze_git_history_mock_repo(tmp_path):
    repo = tmp_path / "test_repo"
    repo.mkdir()

    # Git init and config
    subprocess.run(["git", "init"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "tester@example.com"], cwd=str(repo), check=True, capture_output=True)

    # Commit 1: add file1.py
    f1 = repo / "file1.py"
    f1.write_text("line1\nline2\n", encoding="utf-8")
    subprocess.run(["git", "add", "file1.py"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "Initial commit"], cwd=str(repo), check=True, capture_output=True)

    # Commit 2: modify file1.py with a fix message
    f1.write_text("line1\nline2_fixed\nline3\n", encoding="utf-8")
    subprocess.run(["git", "add", "file1.py"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "Fix typo in file1"], cwd=str(repo), check=True, capture_output=True)

    # Commit 3: add deleted.py, then delete it
    f_del = repo / "deleted.py"
    f_del.write_text("temporary\n", encoding="utf-8")
    subprocess.run(["git", "add", "deleted.py"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "Add temp file"], cwd=str(repo), check=True, capture_output=True)
    f_del.unlink()
    subprocess.run(["git", "add", "deleted.py"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "Remove temp file"], cwd=str(repo), check=True, capture_output=True)

    # Active file in tree
    current_files = [Path("file1.py")]

    out_dir = tmp_path / "out"
    stats = analyze_git_history(repo, current_files, output_dir=out_dir)

    assert len(stats) == 1
    f1_stat = stats[0]
    assert f1_stat["file"] == "file1.py"
    assert f1_stat["commit_count"] == 2
    assert f1_stat["contributor_count"] == 1
    assert f1_stat["bug_fix_commits"] == 1
    assert f1_stat["churn"] >= 3
    assert f1_stat["first_commit_date"] is not None
    assert f1_stat["last_commit_date"] is not None
    assert (out_dir / "git_stats.json").exists()


def test_analyze_git_history_non_git_folder(tmp_path):
    plain_dir = tmp_path / "plain"
    plain_dir.mkdir()
    f = plain_dir / "sample.py"
    f.write_text("x = 10\n", encoding="utf-8")

    stats = analyze_git_history(plain_dir, [Path("sample.py")])
    assert len(stats) == 1
    assert stats[0]["file"] == "sample.py"
    assert stats[0]["commit_count"] == 0
    assert stats[0]["churn"] == 0
