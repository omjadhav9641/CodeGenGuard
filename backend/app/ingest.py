import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Tuple, List, Optional

SKIP_DIR_NAMES = {
    "venv",
    ".venv",
    "env",
    ".env",
    ".git",
    "node_modules",
    "build",
    "dist",
    "__pycache__",
    ".tox",
    ".mypy_cache",
    ".pytest_cache",
    ".hypothesis",
    ".eggs",
}

MAX_TEST_DATA_DIR_SIZE_BYTES = 1024 * 1024  # 1MB

_CA_ENV_VARS = ("GIT_SSL_CAINFO", "SSL_CERT_FILE", "CURL_CA_BUNDLE")
_SSL_ERROR_MARKERS = (
    "schannel:",
    "sec_e_untrusted_root",
    "crypt_e_no_revocation_check",
    "initializesecuritycontext failed",
    "ssl certificate problem",
    "unable to get local issuer certificate",
    "certificate verify failed",
)


def _find_env_ca_bundle() -> Optional[str]:
    """Return the first existing CA bundle file path from standard TLS env vars."""
    for var in _CA_ENV_VARS:
        val = os.environ.get(var, "").strip()
        if val and Path(val).is_file():
            return val
    return None


def _is_ssl_backend_error(stderr: str) -> bool:
    """Return True if git stderr indicates a TLS/certificate backend error."""
    low = stderr.lower()
    return any(marker in low for marker in _SSL_ERROR_MARKERS)


def _run_git_clone(
    url: str,
    target_dir: Path,
    extra_clone_args: List[str],
    git_config_args: List[str],
    env: dict,
) -> subprocess.CompletedProcess:
    """Clean target_dir and run a single git clone invocation."""
    if target_dir.exists():
        shutil.rmtree(target_dir, ignore_errors=True)
    cmd = ["git", *git_config_args, "clone", *extra_clone_args, url, str(target_dir)]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=180, env=env)


def normalize_repo_input(raw_input: str) -> str:
    """Normalize user input URL or path (strip quotes, clean subpaths, add scheme if needed)."""
    val = raw_input.strip().strip("'\"").strip()

    # If it's an existing local directory or Windows drive letter
    p = Path(val)
    if p.is_dir() or (len(val) >= 2 and val[1] == ":" and Path(val).exists()):
        return str(p.resolve())

    # If user provided github.com/owner/repo or similar without protocol, add https://
    if re.match(r"^(?:[a-zA-Z0-9-]+\.)+[a-zA-Z]{2,}/[^/]+/[^/]+", val) and not val.startswith(("http://", "https://", "git@")):
        val = f"https://{val}"

    # Remove subpath from GitHub/GitLab URLs: https://github.com/owner/repo/tree/main/... -> https://github.com/owner/repo
    m = re.match(r"^(https?://(?:www\.)?(?:github|gitlab|bitbucket)\.(?:com|org)/[^/]+/[^/]+)(?:/(?:tree|blob|src)/.*)?$", val, re.IGNORECASE)
    if m:
        val = m.group(1)

    return val.rstrip("/")


def sanitize_repo_id(repo_input: str) -> str:
    """Derive a clean, safe repo_id from a git URL or local path."""
    clean_input = normalize_repo_input(repo_input)
    stripped = clean_input.rstrip("/\\")
    if stripped.endswith(".git"):
        stripped = stripped[:-4]

    # If it's a URL (http, https, ssh)
    if "://" in stripped or "@" in stripped:
        parts = re.split(r"[:/]", stripped)
        parts = [p for p in parts if p and not p.endswith(".git") and p not in ("https", "http", "git", "github.com", "gitlab.com", "bitbucket.org", "www.github.com")]
        if len(parts) >= 2:
            candidate = f"{parts[-2]}_{parts[-1]}"
        elif len(parts) == 1:
            candidate = parts[-1]
        else:
            candidate = "repo"
    else:
        candidate = Path(stripped).name or "repo"

    safe_id = re.sub(r"[^a-zA-Z0-9_\-]", "_", candidate).strip("_")
    return safe_id or "repo"


def clone_or_locate_repo(repo_input: str, base_data_dir: Path) -> Tuple[str, Path]:
    """
    Given a git URL or local folder path, ensure the repository is ready.
    If it's a git URL, clones with full branch history into base_data_dir/repos/<repo_id>.
    Uses --single-branch --no-tags for rapid ingestion while keeping full commit history.
    If it's already cloned and valid, reuses it.
    If it's a local path, validates and returns it.
    """
    normalized = normalize_repo_input(repo_input)
    repo_id = sanitize_repo_id(normalized)
    repos_dir = base_data_dir / "repos"
    repos_dir.mkdir(parents=True, exist_ok=True)

    # 1. Local path check
    local_path = Path(normalized)
    if local_path.is_dir():
        return repo_id, local_path.resolve()

    # 2. Check if already cloned AND valid git repo
    target_repo_dir = repos_dir / repo_id
    git_dir = target_repo_dir / ".git"
    if git_dir.is_dir():
        # Quick validation that git repo is intact
        test_res = subprocess.run(
            ["git", "-C", str(target_repo_dir), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
        )
        if test_res.returncode == 0:
            return repo_id, target_repo_dir.resolve()
        else:
            # Corrupted previous clone, remove and re-clone
            shutil.rmtree(target_repo_dir, ignore_errors=True)

    # 3. Fast clone (full history of default branch, skip tags for maximum speed)
    git_env = os.environ.copy()
    git_env["GIT_TERMINAL_PROMPT"] = "0"

    ca_bundle = _find_env_ca_bundle()
    is_windows = os.name == "nt"
    explicit_backend = os.environ.get("GIT_SSL_BACKEND", "").strip().lower()

    # On Windows, Git defaults to `schannel`, which ignores GIT_SSL_CAINFO /
    # SSL_CERT_FILE / CURL_CA_BUNDLE. When a custom CA bundle is configured in
    # the environment (e.g. a proxy or corporate CA), use OpenSSL with that CA.
    primary_ssl_args: List[str] = []
    if is_windows and ca_bundle and not explicit_backend:
        primary_ssl_args = ["-c", "http.sslBackend=openssl", "-c", f"http.sslCAInfo={ca_bundle}"]
    elif ca_bundle and not os.environ.get("GIT_SSL_CAINFO"):
        primary_ssl_args = ["-c", f"http.sslCAInfo={ca_bundle}"]

    fast_args = ["--single-branch", "--no-tags"]
    try:
        result = _run_git_clone(normalized, target_repo_dir, fast_args, primary_ssl_args, git_env)
        active_ssl_args = primary_ssl_args

        if result.returncode != 0 and is_windows and _is_ssl_backend_error(result.stderr):
            # Fallback across Windows TLS backends while keeping verification enabled.
            if "http.sslBackend=openssl" not in primary_ssl_args:
                alt_ssl_args = ["-c", "http.sslBackend=openssl"]
                if ca_bundle:
                    alt_ssl_args.extend(["-c", f"http.sslCAInfo={ca_bundle}"])
            else:
                alt_ssl_args = ["-c", "http.sslBackend=schannel"]

            alt_res = _run_git_clone(normalized, target_repo_dir, fast_args, alt_ssl_args, git_env)
            if alt_res.returncode == 0 or not _is_ssl_backend_error(alt_res.stderr):
                active_ssl_args = alt_ssl_args
            result = alt_res if (alt_res.returncode == 0 or alt_res.stderr.strip()) else result

        if result.returncode != 0:
            # Fallback to standard clone without --single-branch
            fallback_res = _run_git_clone(normalized, target_repo_dir, [], active_ssl_args, git_env)
            if fallback_res.returncode != 0:
                if target_repo_dir.exists():
                    shutil.rmtree(target_repo_dir, ignore_errors=True)
                err_msg = fallback_res.stderr.strip() or result.stderr.strip() or "Clone failed"
                raise RuntimeError(f"Could not clone repository '{repo_input}': {err_msg}")
    except subprocess.TimeoutExpired:
        if target_repo_dir.exists():
            shutil.rmtree(target_repo_dir, ignore_errors=True)
        raise RuntimeError(f"Git clone timed out after 180s for '{repo_input}'. Please verify the URL and network connection.")

    return repo_id, target_repo_dir.resolve()


def _get_dir_size(path: Path) -> int:
    total = 0
    try:
        for entry in os.scandir(path):
            if entry.is_file(follow_symlinks=False):
                total += entry.stat().st_size
            elif entry.is_dir(follow_symlinks=False):
                total += _get_dir_size(Path(entry.path))
    except (PermissionError, FileNotFoundError):
        pass
    return total


def find_source_files(
    repo_path: Path,
    extensions: Optional[Tuple[str, ...]] = None,
) -> List[Path]:
    """
    Collect all relevant source files matching `extensions` (or active parser's extensions)
    inside repo_path. Skips venv, .git, node_modules, build, dist, __pycache__, egg-info,
    minified JS bundles, and tests data folders > 1MB.
    """
    if extensions is None:
        try:
            from backend.app.parsers import get_parser
        except ImportError:
            from app.parsers import get_parser
        extensions = get_parser().supported_extensions()

    ext_set = {e.lower() for e in extensions}
    source_files: List[Path] = []
    repo_path = repo_path.resolve()

    for root, dirs, files in os.walk(repo_path, topdown=True):
        current_dir = Path(root)

        dirs_to_remove = []
        for d in dirs:
            low = d.lower()
            if low in SKIP_DIR_NAMES or low.endswith(".egg-info"):
                dirs_to_remove.append(d)
                continue

            sub_path = current_dir / d
            rel_parts = [p.lower() for p in sub_path.relative_to(repo_path).parts]
            has_test = any("test" in part for part in rel_parts)
            has_data = any("data" in part or "fixture" in part for part in rel_parts)
            if has_test and has_data:
                try:
                    if _get_dir_size(sub_path) > MAX_TEST_DATA_DIR_SIZE_BYTES:
                        dirs_to_remove.append(d)
                except Exception:
                    pass

        for d in dirs_to_remove:
            dirs.remove(d)

        for file in files:
            low_name = file.lower()
            if low_name.endswith((".min.js", ".bundle.js")):
                continue
            ext = Path(low_name).suffix
            if ext in ext_set:
                file_path = current_dir / file
                rel_parts = [p.lower() for p in file_path.relative_to(repo_path).parts]
                if any("test" in p for p in rel_parts) and any("data" in p for p in rel_parts):
                    try:
                        if file_path.stat().st_size > MAX_TEST_DATA_DIR_SIZE_BYTES:
                            continue
                    except Exception:
                        pass
                source_files.append(file_path.relative_to(repo_path))

    return sorted(source_files, key=lambda p: p.as_posix())


def find_python_files(repo_path: Path) -> List[Path]:
    """
    Collect all relevant .py files inside repo_path.
    """
    return find_source_files(repo_path, extensions=(".py",))
