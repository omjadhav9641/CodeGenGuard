import json
import re
import subprocess
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Dict, List, Set, Any, Optional

BUG_FIX_PATTERN = re.compile(
    r"\b(fix(es|ed|ing)?|bugs?|patch(es|ed)?|errors?)\b",
    re.IGNORECASE,
)


def resolve_git_rename(path_str: str) -> str:
    """
    Resolve git log --numstat rename syntax to the target/new file path.
    Examples:
      - 'src/{old => new}/core.py' -> 'src/new/core.py'
      - '{old => new}/test.py' -> 'new/test.py'
      - 'a/b/{old => }/c.py' -> 'a/b/c.py'
      - 'old.py => new.py' -> 'new.py'
    """
    p = path_str.strip()
    if "{" in p and "=>" in p:
        p = re.sub(r"\{[^{}]*=>\s*([^{}]*)\}", r"\1", p)
        p = re.sub(r"/+", "/", p)
        return p.strip("/")
    elif " => " in p:
        return p.split(" => ")[-1].strip()
    return p


def analyze_git_history(
    repo_path: Path,
    current_python_files: List[Path],
    output_dir: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    """
    Analyze git history for files in the current tree:
    - commit_count
    - lines_added
    - lines_deleted
    - churn (added + deleted)
    - contributor_count
    - first_commit_date
    - last_commit_date
    - commits_last_90_days
    - bug_fix_commits
    Handles renames and ignores deleted files (only current_python_files are tracked).
    """
    # Normalize current file paths to forward slashes for matching
    valid_files_set: Set[str] = {p.as_posix() for p in current_python_files}

    # Tracking dictionaries per file
    file_stats: Dict[str, Dict[str, Any]] = {
        f: {
            "file": f,
            "commit_count": 0,
            "lines_added": 0,
            "lines_deleted": 0,
            "churn": 0,
            "contributors": set(),
            "first_commit_date": None,
            "last_commit_date": None,
            "commits_last_90_days": 0,
            "bug_fix_commits": 0,
            "commit_hashes": set(),
        }
        for f in valid_files_set
    }

    # Verify if repo_path has a .git directory
    git_dir = repo_path / ".git"
    if not git_dir.exists():
        # Fallback for non-git folders: return 0-filled stats
        output_list = []
        for f in sorted(valid_files_set):
            item = dict(file_stats[f])
            item["contributor_count"] = 0
            del item["contributors"]
            del item["commit_hashes"]
            output_list.append(item)
        if output_dir:
            output_dir.mkdir(parents=True, exist_ok=True)
            (output_dir / "git_stats.json").write_text(
                json.dumps(output_list, indent=2), encoding="utf-8"
            )
        return output_list

    # Run git log with numstat and format delimiter
    # COMMIT:<hash>\t<author>\t<iso_date>\t<subject>
    # Restricting to -- "*.py" significantly speeds up git log in large repositories
    cmd_fast = [
        "git",
        "log",
        "--numstat",
        "--format=COMMIT:%H%x09%an%x09%aI%x09%s",
        "--",
        "*.py",
    ]
    cmd_fallback = [
        "git",
        "log",
        "--numstat",
        "--format=COMMIT:%H%x09%an%x09%aI%x09%s",
    ]

    try:
        proc = subprocess.run(
            cmd_fast,
            cwd=str(repo_path),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            raw_output = proc.stdout
        else:
            # Fallback without pathspec
            fallback_proc = subprocess.run(
                cmd_fallback,
                cwd=str(repo_path),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=120,
            )
            raw_output = fallback_proc.stdout if fallback_proc.returncode == 0 else ""
    except Exception:
        raw_output = ""

    now = datetime.now(timezone.utc)
    cutoff_90_days = now - timedelta(days=90)

    current_commit_hash: Optional[str] = None
    current_author: Optional[str] = None
    current_date_str: Optional[str] = None
    current_is_bug_fix = False
    current_commit_dt: Optional[datetime] = None

    for line in raw_output.splitlines():
        line = line.strip()
        if not line:
            continue

        if line.startswith("COMMIT:"):
            parts = line[len("COMMIT:"):].split("\t", 3)
            current_commit_hash = parts[0] if len(parts) > 0 else ""
            current_author = parts[1] if len(parts) > 1 else "Unknown"
            current_date_str = parts[2] if len(parts) > 2 else ""
            subject = parts[3] if len(parts) > 3 else ""

            current_is_bug_fix = bool(BUG_FIX_PATTERN.search(subject))

            # Parse ISO date
            current_commit_dt = None
            if current_date_str:
                try:
                    # Parse ISO-8601 (handles timezone offsets like +00:00 or Z)
                    current_commit_dt = datetime.fromisoformat(current_date_str)
                    if current_commit_dt.tzinfo is None:
                        current_commit_dt = current_commit_dt.replace(tzinfo=timezone.utc)
                except Exception:
                    current_commit_dt = None
            continue

        # Otherwise, parse numstat line: <added>\t<deleted>\t<path>
        numstat_parts = line.split("\t", 2)
        if len(numstat_parts) != 3:
            continue

        added_str, deleted_str, raw_filepath = numstat_parts
        resolved_path = resolve_git_rename(raw_filepath).replace("\\", "/")

        # Only process files in current tree
        if resolved_path not in file_stats:
            continue

        st = file_stats[resolved_path]

        # Lines added & deleted (handle "-" for binary files)
        try:
            added = int(added_str) if added_str != "-" else 0
        except ValueError:
            added = 0

        try:
            deleted = int(deleted_str) if deleted_str != "-" else 0
        except ValueError:
            deleted = 0

        st["lines_added"] += added
        st["lines_deleted"] += deleted
        st["churn"] = st["lines_added"] + st["lines_deleted"]

        if current_commit_hash and current_commit_hash not in st["commit_hashes"]:
            st["commit_hashes"].add(current_commit_hash)
            st["commit_count"] += 1

            if current_author:
                st["contributors"].add(current_author)

            if current_is_bug_fix:
                st["bug_fix_commits"] += 1

            if current_commit_dt is not None:
                if current_commit_dt >= cutoff_90_days:
                    st["commits_last_90_days"] += 1

                # Update first and last commit dates
                if current_date_str:
                    if st["last_commit_date"] is None:
                        st["last_commit_date"] = current_date_str
                    # Git log is in reverse chronological order (newest first)
                    # So the first time we see a commit, it's the last_commit_date,
                    # and the last time we see a commit, it's the first_commit_date.
                    st["first_commit_date"] = current_date_str

    # Format final output list
    output_list: List[Dict[str, Any]] = []
    for f in sorted(valid_files_set):
        st = file_stats[f]
        output_list.append(
            {
                "file": f,
                "commit_count": st["commit_count"],
                "lines_added": st["lines_added"],
                "lines_deleted": st["lines_deleted"],
                "churn": st["churn"],
                "contributor_count": len(st["contributors"]),
                "first_commit_date": st["first_commit_date"],
                "last_commit_date": st["last_commit_date"],
                "commits_last_90_days": st["commits_last_90_days"],
                "bug_fix_commits": st["bug_fix_commits"],
            }
        )

    if output_dir:
        output_dir.mkdir(parents=True, exist_ok=True)
        out_file = output_dir / "git_stats.json"
        out_file.write_text(json.dumps(output_list, indent=2), encoding="utf-8")

    return output_list
