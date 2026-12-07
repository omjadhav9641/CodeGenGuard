import ast
import re
import subprocess
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import networkx as nx
import pandas as pd
import radon.complexity as cc
from radon.visitors import Function

try:
    from backend.app.gitstats import resolve_git_rename
    from backend.app.graph import build_repo_index, resolve_import_target
    from backend.app.ingest import SKIP_DIR_NAMES
    from backend.app.risk import compute_repo_risk_scores
except ImportError:
    from app.gitstats import resolve_git_rename
    from app.graph import build_repo_index, resolve_import_target
    from app.ingest import SKIP_DIR_NAMES
    from app.risk import compute_repo_risk_scores

# Module 5 label definition: bug-fix keywords in commit subject within 90 days after snapshot T.
BUG_FIX_LABEL_PATTERN = re.compile(
    r"\b(fix(es|ed|ing)?|bugs?|patch(es|ed)?|errors?|issues?)\b",
    re.IGNORECASE,
)

LABEL_WINDOW_DAYS = 90
MAX_SNAPSHOT_BLOB_BYTES = 1024 * 1024  # 1MB safety cap per file


@dataclass
class ParsedCommit:
    commit_hash: str
    author: str
    dt: datetime
    subject: str
    is_bug_fix: bool
    changes: List[Tuple[int, int, str, Optional[str]]]  # (added, deleted, new_path, old_path_if_rename)


def _extract_old_rename_path(raw_filepath: str) -> Optional[str]:
    """If raw_filepath is a git --numstat rename entry, return the pre-rename path."""
    p = raw_filepath.strip()
    if "{" in p and "=>" in p:
        old_p = re.sub(r"\{([^{}]*?)\s*=>[^{}]*\}", r"\1", p)
        old_p = re.sub(r"/+", "/", old_p).strip("/")
        return old_p.replace("\\", "/")
    if " => " in p:
        return p.split(" => ", 1)[0].strip().replace("\\", "/")
    return None


def _parse_repo_commits(repo_path: Path) -> List[ParsedCommit]:
    """Parse git log --numstat chronologically (oldest -> newest)."""
    cmd = [
        "git",
        "log",
        "--reverse",
        "--numstat",
        "--format=COMMIT:%H%x09%an%x09%aI%x09%s",
    ]
    proc = subprocess.run(
        cmd,
        cwd=str(repo_path),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git log failed in {repo_path}: {proc.stderr.strip()}")

    commits: List[ParsedCommit] = []
    current: Optional[ParsedCommit] = None

    for raw_line in proc.stdout.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        if line.startswith("COMMIT:"):
            if current is not None:
                commits.append(current)
            parts = line[len("COMMIT:") :].split("\t", 3)
            c_hash = parts[0] if len(parts) > 0 else ""
            author = parts[1] if len(parts) > 1 else "Unknown"
            date_str = parts[2] if len(parts) > 2 else ""
            subject = parts[3] if len(parts) > 3 else ""

            try:
                dt = datetime.fromisoformat(date_str)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                else:
                    dt = dt.astimezone(timezone.utc)
            except Exception:
                dt = None

            if dt is None:
                current = None
                continue

            current = ParsedCommit(
                commit_hash=c_hash,
                author=author,
                dt=dt,
                subject=subject,
                is_bug_fix=bool(BUG_FIX_LABEL_PATTERN.search(subject)),
                changes=[],
            )
            continue

        if current is None:
            continue

        parts = line.split("\t", 2)
        if len(parts) != 3:
            continue
        added_s, deleted_s, raw_path = parts
        try:
            added = int(added_s) if added_s != "-" else 0
        except ValueError:
            added = 0
        try:
            deleted = int(deleted_s) if deleted_s != "-" else 0
        except ValueError:
            deleted = 0

        new_path = resolve_git_rename(raw_path).replace("\\", "/")
        old_path = _extract_old_rename_path(raw_path)
        current.changes.append((added, deleted, new_path, old_path))

    if current is not None:
        commits.append(current)

    commits.sort(key=lambda c: c.dt)
    return commits


def _should_keep_py_path(rel_path: str) -> bool:
    if not rel_path.endswith(".py"):
        return False
    parts = [p.lower() for p in Path(rel_path).parts[:-1]]
    for part in parts:
        if part in SKIP_DIR_NAMES or part.endswith(".egg-info"):
            return False
    return True


def _commit_at_or_before(repo_path: Path, snapshot_dt: datetime) -> Optional[str]:
    proc = subprocess.run(
        ["git", "rev-list", "-n", "1", f"--before={snapshot_dt.isoformat()}", "HEAD"],
        cwd=str(repo_path),
        capture_output=True,
        text=True,
        timeout=30,
    )
    if proc.returncode != 0:
        return None
    sha = proc.stdout.strip()
    return sha or None


def _list_snapshot_py_files(repo_path: Path, commit_sha: str) -> List[str]:
    proc = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", commit_sha],
        cwd=str(repo_path),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    if proc.returncode != 0:
        return []
    files = [line.strip().replace("\\", "/") for line in proc.stdout.splitlines() if line.strip()]
    return sorted(f for f in files if _should_keep_py_path(f))


def _read_snapshot_blobs(repo_path: Path, commit_sha: str, rel_paths: List[str]) -> Dict[str, str]:
    """Read file contents at commit_sha in a single `git cat-file --batch` call."""
    if not rel_paths:
        return {}

    query_input = "".join(f"{commit_sha}:{p}\n" for p in rel_paths).encode("utf-8")
    proc = subprocess.run(
        ["git", "cat-file", "--batch"],
        cwd=str(repo_path),
        input=query_input,
        capture_output=True,
        timeout=120,
    )
    if proc.returncode != 0:
        return {}

    raw = proc.stdout
    pos = 0
    contents: Dict[str, str] = {}
    n = len(raw)

    for rel_p in rel_paths:
        nl = raw.find(b"\n", pos)
        if nl == -1:
            break
        header = raw[pos:nl].decode("utf-8", errors="replace").strip()
        pos = nl + 1

        if header.endswith(" missing"):
            continue
        parts = header.split()
        if len(parts) < 3:
            break
        try:
            size = int(parts[2])
        except ValueError:
            break

        blob = raw[pos : pos + size]
        pos += size
        if pos < n and raw[pos : pos + 1] == b"\n":
            pos += 1

        if size <= MAX_SNAPSHOT_BLOB_BYTES:
            contents[rel_p] = blob.decode("utf-8", errors="replace")

    return contents


def _compute_snapshot_code_and_graph(
    file_contents: Dict[str, str],
) -> Tuple[Dict[str, Dict[str, float]], Dict[str, Dict[str, float]]]:
    """Compute AST/Radon metrics and NetworkX dependency graph metrics from snapshot source texts."""
    py_paths = [Path(f) for f in sorted(file_contents.keys())]
    repo_index = build_repo_index(py_paths)

    G = nx.DiGraph()
    for p in py_paths:
        f_str = p.as_posix()
        G.add_node(f_str)

    metrics_map: Dict[str, Dict[str, float]] = {}
    for p in py_paths:
        f_str = p.as_posix()
        content = file_contents[f_str]
        lines = content.splitlines()
        loc = len(lines)
        cc_avg = 0.0
        cc_max = 0.0

        if loc > 0:
            try:
                tree = ast.parse(content, filename=f_str)
                for node in ast.walk(tree):
                    if isinstance(node, (ast.Import, ast.ImportFrom)):
                        for target in resolve_import_target(f_str, node, repo_index):
                            if target != f_str and G.has_node(target):
                                G.add_edge(f_str, target)
            except Exception:
                pass

            try:
                visitor = cc.ComplexityVisitor.from_code(content)
                func_blocks = [b for b in visitor.blocks if isinstance(b, Function)]
                if func_blocks:
                    complexities = [b.complexity for b in func_blocks]
                    cc_avg = round(sum(complexities) / len(complexities), 2)
                    cc_max = float(max(complexities))
                elif visitor.classes:
                    complexities = [c.real_complexity for c in visitor.classes]
                    cc_avg = round(sum(complexities) / len(complexities), 2)
                    cc_max = float(max(complexities))
                else:
                    top_cc = max(visitor.complexity, 1)
                    cc_avg = float(top_cc)
                    cc_max = float(top_cc)
            except Exception:
                cc_avg = 1.0
                cc_max = 1.0

        metrics_map[f_str] = {
            "loc": float(loc),
            "cc_avg": float(cc_avg),
            "cc_max": float(cc_max),
        }

    if len(G) > 0:
        try:
            pr_map = nx.pagerank(G, alpha=0.85, max_iter=200)
        except Exception:
            pr_map = {node: 1.0 / len(G) for node in G.nodes()}
    else:
        pr_map = {}

    graph_map: Dict[str, Dict[str, float]] = {}
    for node in G.nodes():
        graph_map[node] = {
            "in_degree": float(G.in_degree(node)),
            "out_degree": float(G.out_degree(node)),
            "pagerank": round(float(pr_map.get(node, 0.0)), 6),
        }

    return metrics_map, graph_map


def choose_snapshot_dates(
    first_dt: datetime,
    last_dt: datetime,
    num_snapshots: int = 8,
    min_history_days: int = 180,
    future_window_days: int = LABEL_WINDOW_DAYS,
) -> List[datetime]:
    """
    Pick evenly spaced snapshot dates T across [first_dt + min_history_days, last_dt - future_window_days].
    Returns empty list if the usable span is too short.
    """
    start_dt = first_dt + timedelta(days=min_history_days)
    end_dt = last_dt - timedelta(days=future_window_days)
    if end_dt <= start_dt:
        # Fallback for medium-history repos (at least 120 days total)
        start_dt = first_dt + timedelta(days=30)
        end_dt = last_dt - timedelta(days=future_window_days)
        if end_dt <= start_dt:
            return []

    if num_snapshots <= 1:
        return [end_dt]

    total_seconds = (end_dt - start_dt).total_seconds()
    step = total_seconds / (num_snapshots - 1)
    return [start_dt + timedelta(seconds=step * i) for i in range(num_snapshots)]


def build_repo_snapshot_dataset(
    repo_path: Path,
    repo_id: str,
    num_snapshots: int = 8,
    snapshot_dates: Optional[List[datetime]] = None,
) -> pd.DataFrame:
    """
    Build a leak-free temporal dataset of file snapshots for one repository.
    At each snapshot date T:
      - Features are extracted ONLY from the tree at T and commits with dt <= T.
      - Label = 1 if the file received a bug-fix commit in (T, T + 90 days], else 0.
    """
    commits = _parse_repo_commits(repo_path)
    if not commits:
        return pd.DataFrame()

    first_dt = commits[0].dt
    last_dt = commits[-1].dt

    snapshots = snapshot_dates or choose_snapshot_dates(
        first_dt, last_dt, num_snapshots=num_snapshots
    )
    if not snapshots:
        return pd.DataFrame()

    rows: List[Dict[str, Any]] = []

    for snap_idx, T in enumerate(sorted(snapshots)):
        commit_sha = _commit_at_or_before(repo_path, T)
        if not commit_sha:
            continue

        py_files = _list_snapshot_py_files(repo_path, commit_sha)
        if not py_files:
            continue

        file_contents = _read_snapshot_blobs(repo_path, commit_sha, py_files)
        if not file_contents:
            continue

        metrics_map, graph_map = _compute_snapshot_code_and_graph(file_contents)

        # 1. Accumulate git features strictly from commits <= T (chronological)
        hist: Dict[str, Dict[str, Any]] = {}
        for c in commits:
            if c.dt > T:
                break
            seen_in_commit: Set[str] = set()
            for added, deleted, new_p, old_p in c.changes:
                if old_p and old_p in hist and old_p != new_p and new_p not in hist:
                    hist[new_p] = hist.pop(old_p)

                entry = hist.setdefault(
                    new_p,
                    {
                        "commit_count": 0,
                        "churn": 0,
                        "contributors": set(),
                        "first_dt": c.dt,
                        "bug_fix_commits": 0,
                    },
                )
                entry["churn"] += added + deleted
                if new_p not in seen_in_commit:
                    seen_in_commit.add(new_p)
                    entry["commit_count"] += 1
                    if c.author:
                        entry["contributors"].add(c.author)
                    if c.is_bug_fix:
                        entry["bug_fix_commits"] += 1

        # 2. Compute future 90-day bug-fix labels strictly in (T, T + 90 days]
        horizon_end = T + timedelta(days=LABEL_WINDOW_DAYS)
        tracked_to_snap: Dict[str, str] = {f: f for f in file_contents.keys()}
        labels: Dict[str, int] = {f: 0 for f in file_contents.keys()}

        for c in commits:
            if c.dt <= T:
                continue
            if c.dt > horizon_end:
                break
            for _, _, new_p, old_p in c.changes:
                if old_p and old_p in tracked_to_snap and old_p != new_p:
                    tracked_to_snap[new_p] = tracked_to_snap[old_p]
                target_snap_file = tracked_to_snap.get(new_p)
                if target_snap_file and c.is_bug_fix:
                    labels[target_snap_file] = 1

        # 3. Compute existing heuristic risk score at T (for Variant A comparison)
        merged_at_t: List[Dict[str, Any]] = []
        for f_str in sorted(file_contents.keys()):
            h = hist.get(f_str)
            m = metrics_map.get(f_str, {"loc": 0.0, "cc_avg": 0.0, "cc_max": 0.0})
            g = graph_map.get(f_str, {"in_degree": 0.0, "out_degree": 0.0, "pagerank": 0.0})
            age_days = (
                max(0.0, (T - h["first_dt"]).total_seconds() / 86400.0) if h else 0.0
            )
            merged_at_t.append(
                {
                    "file": f_str,
                    "loc": int(m["loc"]),
                    "cc_avg": m["cc_avg"],
                    "cc_max": m["cc_max"],
                    "churn": int(h["churn"]) if h else 0,
                    "commit_count": int(h["commit_count"]) if h else 0,
                    "contributor_count": len(h["contributors"]) if h else 0,
                    "age_days": round(age_days, 2),
                    "bug_fix_commits": int(h["bug_fix_commits"]) if h else 0,
                    "in_degree": int(g["in_degree"]),
                    "out_degree": int(g["out_degree"]),
                    "pagerank": g["pagerank"],
                }
            )

        heuristic_scored = compute_repo_risk_scores(merged_at_t, output_dir=None)
        for item in heuristic_scored:
            f_str = item["file"]
            rows.append(
                {
                    "repo_id": repo_id,
                    "snapshot_index": snap_idx,
                    "snapshot_date": T.isoformat(),
                    "snapshot_ts": T.timestamp(),
                    "file": f_str,
                    "loc": float(item["loc"]),
                    "cc_avg": float(item["cc_avg"]),
                    "cc_max": float(item["cc_max"]),
                    "churn": float(item["churn"]),
                    "commit_count": float(item["commit_count"]),
                    "contributors": float(item["contributor_count"]),
                    "age_days": float(item["age_days"]),
                    "bug_fix_commits": float(item["bug_fix_commits"]),
                    "in_degree": float(item["in_degree"]),
                    "out_degree": float(item["out_degree"]),
                    "pagerank": float(item["pagerank"]),
                    "heuristic_score": float(item["risk_score"]),
                    "label": int(labels.get(f_str, 0)),
                }
            )

    return pd.DataFrame(rows)
