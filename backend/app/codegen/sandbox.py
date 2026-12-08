from pathlib import Path
import shutil
import subprocess
from typing import Any, Dict, List, Optional

DEFAULT_PY_SANDBOX_IMAGE = "codegenguard-sandbox-py:latest"
DEFAULT_NODE_SANDBOX_IMAGE = "codegenguard-sandbox-node:latest"


def is_sandbox_image_present(image: str) -> bool:
    """Return True if the requested Docker sandbox image exists locally."""
    if not shutil.which("docker"):
        return False
    try:
        proc = subprocess.run(
            ["docker", "image", "inspect", image],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return proc.returncode == 0
    except Exception:
        return False


def check_sandbox_availability(sandbox_mode: str, image: str = DEFAULT_PY_SANDBOX_IMAGE) -> Dict[str, Any]:
    """
    Verify whether Docker sandbox execution is enabled, daemon is running,
    and the required local sandbox image is built.
    """
    if sandbox_mode == "off":
        return {"ready": False, "reason": "sandbox disabled via CODEGEN_SANDBOX=off"}

    if not shutil.which("docker"):
        return {"ready": False, "reason": "sandbox unavailable: docker CLI not found on PATH"}

    try:
        info = subprocess.run(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            capture_output=True,
            text=True,
            timeout=3,
        )
        if info.returncode != 0:
            err = (info.stderr or info.stdout or "Docker daemon not running").strip().splitlines()
            return {"ready": False, "reason": f"sandbox unavailable: {err[0] if err else 'Docker daemon offline'}"}
    except subprocess.TimeoutExpired:
        return {"ready": False, "reason": "sandbox unavailable: Docker daemon check timed out"}
    except Exception as exc:
        return {"ready": False, "reason": f"sandbox unavailable: {type(exc).__name__}: {exc}"}

    if not is_sandbox_image_present(image):
        return {
            "ready": False,
            "reason": (
                f"sandbox unavailable: image '{image}' is not built locally "
                "(build with docker/sandbox/Dockerfile.python or Dockerfile.node)"
            ),
        }

    return {"ready": True, "reason": None, "image": image}


def run_in_docker_sandbox(
    workspace: Path,
    command: List[str],
    image: str = DEFAULT_PY_SANDBOX_IMAGE,
    timeout_sec: int = 60,
    env: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """
    Execute a validation command inside a hardened, network-isolated Docker container
    against a throwaway workspace copy.
    """
    docker_cmd = [
        "docker",
        "run",
        "--rm",
        "--network=none",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--cpus=1.0",
        "--memory=512m",
        "--pids-limit=128",
        "--tmpfs=/tmp:rw,noexec,nosuid,size=128m",
        "-e",
        "HOME=/tmp",
        "-e",
        "PYTHONDONTWRITEBYTECODE=1",
        "-w",
        "/workspace",
        "-v",
        f"{str(workspace.resolve())}:/workspace:rw",
    ]
    if env:
        for k, v in env.items():
            docker_cmd.extend(["-e", f"{k}={v}"])
    docker_cmd.append(image)
    docker_cmd.extend(command)

    try:
        proc = subprocess.run(
            docker_cmd,
            capture_output=True,
            text=True,
            timeout=timeout_sec,
        )
        combined = "\n".join(part for part in (proc.stdout, proc.stderr) if part).strip()
        return {
            "returncode": proc.returncode,
            "timed_out": False,
            "output": combined,
        }
    except subprocess.TimeoutExpired as exc:
        out = ((exc.stdout or "") + "\n" + (exc.stderr or "")).strip()
        return {
            "returncode": -1,
            "timed_out": True,
            "output": f"Timed out after {timeout_sec}s.\n{out}".strip(),
        }
