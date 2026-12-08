from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from typing import Any, Dict, List, Optional, Set, Tuple

_COPY_SKIP_DIRS = {
    "venv",
    ".venv",
    "env",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".tox",
    ".eggs",
}

_PROTECTED_FILENAMES = {
    ".env",
    ".pypirc",
    ".npmrc",
    ".netrc",
    "id_rsa",
    "id_ed25519",
}

_PROTECTED_EXTS = {".pem", ".key", ".p12", ".pfx", ".jks", ".keystore"}
_SECRET_CONFIG_EXTS = {".env", ".yml", ".yaml", ".json", ".toml", ".ini", ".cfg", ".conf", ".txt"}


def _normalize_diff_path(raw_path: str) -> str:
    val = raw_path.strip().strip('"').strip("'").replace("\\", "/")
    if val in ("/dev/null", "dev/null"):
        return "/dev/null"
    if val.startswith(("a/", "b/")):
        val = val[2:]
    while val.startswith("./"):
        val = val[2:]
    return val


def normalize_unified_diff(raw_diff: str) -> str:
    """Normalize line endings to LF and guarantee a trailing newline if non-empty."""
    text = (raw_diff or "").replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    if not text.strip():
        return ""
    return text + "\n"


def is_protected_path(rel_path: str) -> Optional[str]:
    """Return a refusal reason if rel_path targets .git, traversal, absolute path, or env/CI secrets."""
    norm = rel_path.replace("\\", "/")
    if not norm:
        return "Empty file path in diff."
    if norm.startswith("/") or re.match(r"^[A-Za-z]:", norm):
        return f"Absolute path refused: {rel_path}"
    parts = [p for p in norm.split("/") if p]
    if ".." in parts:
        return f"Path traversal ('..') refused: {rel_path}"
    if ".git" in parts:
        return f"Modifications under '.git' are refused: {rel_path}"

    name = parts[-1].lower()
    if name in _PROTECTED_FILENAMES or name.startswith(".env.") or name.startswith("id_rsa") or name.startswith("id_ed25519"):
        return f"Modifications to env/credential file refused: {rel_path}"
    if Path(name).suffix.lower() in _PROTECTED_EXTS:
        return f"Modifications to private key/certificate file refused: {rel_path}"
    if ".github" in parts and any("secret" in p.lower() for p in parts):
        return f"Modifications to CI secrets file refused: {rel_path}"
    if any(tok in name for tok in ("secret", "credential")) and Path(name).suffix.lower() in _SECRET_CONFIG_EXTS:
        return f"Modifications to secret/credential config file refused: {rel_path}"
    return None


def parse_unified_diff(raw_diff: str) -> Dict[str, Any]:
    """
    Parse unified diff text into touched files, hunk counts, line stats, and binary flags.
    """
    norm = normalize_unified_diff(raw_diff)
    if not norm:
        return {
            "normalized_diff": "",
            "files": [],
            "hunks": 0,
            "added_lines": 0,
            "deleted_lines": 0,
            "changed_lines": 0,
            "has_binary": False,
            "parse_error": "Diff is empty.",
        }

    has_binary = False
    files_ordered: List[str] = []
    seen_files: Set[str] = set()
    raw_paths: List[str] = []

    def _record_file(candidate: str) -> None:
        if not candidate or candidate == "/dev/null":
            return
        raw_paths.append(candidate)
        p = _normalize_diff_path(candidate)
        if p and p != "/dev/null" and p not in seen_files:
            seen_files.add(p)
            files_ordered.append(p)

    hunks = 0
    added_lines = 0
    deleted_lines = 0
    in_hunk = False

    for line in norm.splitlines():
        if line.startswith("GIT binary patch") or (line.startswith("Binary files ") and line.endswith(" differ")):
            has_binary = True
            continue
        if line.startswith("diff --git "):
            in_hunk = False
            m = re.match(r"^diff --git\s+(\S+)\s+(\S+)$", line)
            if m:
                _record_file(m.group(1))
                _record_file(m.group(2))
            continue
        if line.startswith("--- "):
            in_hunk = False
            _record_file(line[4:].split("\t", 1)[0])
            continue
        if line.startswith("+++ "):
            in_hunk = False
            _record_file(line[4:].split("\t", 1)[0])
            continue
        if line.startswith(("rename from ", "rename to ")):
            in_hunk = False
            _record_file(line.split(" ", 2)[2])
            continue
        if line.startswith("@@ "):
            in_hunk = True
            hunks += 1
            continue
        if in_hunk:
            if line.startswith("+"):
                added_lines += 1
            elif line.startswith("-"):
                deleted_lines += 1

    parse_error: Optional[str] = None
    if has_binary:
        parse_error = "Binary diffs are refused."
    elif not files_ordered:
        parse_error = "No valid file headers ('---'/'+++') found in diff."
    elif hunks == 0:
        parse_error = "No valid unified diff hunks ('@@ ... @@') found in diff."

    return {
        "normalized_diff": norm,
        "files": files_ordered,
        "raw_paths": raw_paths,
        "hunks": hunks,
        "added_lines": added_lines,
        "deleted_lines": deleted_lines,
        "changed_lines": added_lines + deleted_lines,
        "has_binary": has_binary,
        "parse_error": parse_error,
    }


def check_diff_safety(
    parsed_diff: Dict[str, Any],
    max_files: int,
    max_diff_lines: int,
) -> List[str]:
    """Validate a parsed diff against path, secret, file-count, and size limits."""
    violations: List[str] = []
    if parsed_diff.get("has_binary"):
        violations.append("Binary file changes are refused.")
    if parsed_diff.get("parse_error") and not parsed_diff.get("has_binary"):
        violations.append(str(parsed_diff["parse_error"]))

    raw_paths = parsed_diff.get("raw_paths") or []
    for raw_p in raw_paths:
        stripped = raw_p.strip().strip('"').strip("'").replace("\\", "/")
        if stripped in ("/dev/null", "dev/null"):
            continue
        if stripped.startswith(("a/", "b/")):
            stripped = stripped[2:]
        reason = is_protected_path(stripped)
        if reason and reason not in violations:
            violations.append(reason)

    files = parsed_diff.get("files") or []
    if len(files) > max_files:
        violations.append(f"Diff touches {len(files)} files, exceeding limit of {max_files}.")

    changed_lines = int(parsed_diff.get("changed_lines") or 0)
    if changed_lines > max_diff_lines:
        violations.append(f"Diff changes {changed_lines} lines, exceeding limit of {max_diff_lines}.")

    return violations


def copy_repo_to_temp(repo_path: Path, include_git: bool = False) -> Path:
    """Copy repo_path into a fresh temporary directory for isolated patch checks."""
    tmp_root = Path(tempfile.mkdtemp(prefix="codegenguard_ws_"))
    workspace = tmp_root / "repo"

    skip_names = set(_COPY_SKIP_DIRS)
    if not include_git:
        skip_names.add(".git")

    def _ignore(directory: str, names: List[str]) -> Set[str]:
        return {n for n in names if n in skip_names or n.endswith(".egg-info")}

    shutil.copytree(repo_path, workspace, ignore=_ignore, symlinks=False)
    return workspace


def cleanup_temp_workspace(workspace: Optional[Path]) -> None:
    """Remove temporary workspace directory created by copy_repo_to_temp."""
    if workspace is None:
        return
    root = workspace.parent if workspace.name == "repo" else workspace
    shutil.rmtree(root, ignore_errors=True)


def dry_run_apply_patch(
    repo_path: Path,
    diff_text: str,
    apply_changes: bool = False,
) -> Tuple[bool, str, Optional[Path]]:
    """
    Run `git apply --check` inside a throwaway copy of repo_path.
    If apply_changes is True and check passes, applies the patch to that temp copy
    and returns its Path (caller must call cleanup_temp_workspace); otherwise cleans up.
    """
    norm = normalize_unified_diff(diff_text)
    if not norm:
        return False, "Cannot apply empty diff.", None

    workspace: Optional[Path] = None
    try:
        workspace = copy_repo_to_temp(repo_path, include_git=False)
        patch_file = workspace.parent / "candidate.patch"
        patch_file.write_text(norm, encoding="utf-8", newline="\n")

        check_proc = subprocess.run(
            ["git", "-C", str(workspace), "apply", "--check", str(patch_file)],
            capture_output=True,
            text=True,
            timeout=20,
        )
        if check_proc.returncode != 0:
            err = (check_proc.stderr or check_proc.stdout or "git apply --check failed").strip()
            cleanup_temp_workspace(workspace)
            return False, err, None

        if apply_changes:
            apply_proc = subprocess.run(
                ["git", "-C", str(workspace), "apply", str(patch_file)],
                capture_output=True,
                text=True,
                timeout=20,
            )
            if apply_proc.returncode != 0:
                err = (apply_proc.stderr or apply_proc.stdout or "git apply failed").strip()
                cleanup_temp_workspace(workspace)
                return False, err, None
            return True, "Patch applied cleanly to temporary workspace.", workspace

        cleanup_temp_workspace(workspace)
        return True, "git apply --check passed.", None
    except Exception as exc:
        cleanup_temp_workspace(workspace)
        return False, f"{type(exc).__name__}: {exc}", None
