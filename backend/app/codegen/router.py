import shutil
import subprocess
import sys
from typing import Any, Dict, List

from fastapi import APIRouter, HTTPException, status

try:
    from backend.app import config as app_config
    from backend.app.codegen.context import retrieve_codegen_context
    from backend.app.codegen.models import (
        ChangeRequest,
        CodegenStatusResponse,
        Proposal,
        RetrievedContext,
        ReviewDecision,
        ValidationReport,
    )
    from backend.app.codegen.proposer import generate_change_proposal
    from backend.app.codegen.review import handle_review_decision
    from backend.app.codegen.store import CodegenStore
    from backend.app.codegen.validators import validate_proposal
    from backend.app.config import get_codegen_config
    from backend.app.storage import get_result_store
except ImportError:
    from app import config as app_config
    from app.codegen.context import retrieve_codegen_context
    from app.codegen.models import (
        ChangeRequest,
        CodegenStatusResponse,
        Proposal,
        RetrievedContext,
        ReviewDecision,
        ValidationReport,
    )
    from app.codegen.proposer import generate_change_proposal
    from app.codegen.review import handle_review_decision
    from app.codegen.store import CodegenStore
    from app.codegen.validators import validate_proposal
    from app.config import get_codegen_config
    from app.storage import get_result_store

router = APIRouter(tags=["codegen"])


def _probe_cli_tool(
    cmd: List[str],
    display_name: str,
    timeout: int = 3,
) -> Dict[str, Any]:
    """Probe whether a CLI validator binary exists and report its version line."""
    exe = shutil.which(cmd[0])
    if not exe:
        return {
            "available": False,
            "path": None,
            "version": None,
            "reason": f"'{cmd[0]}' executable not found on PATH",
        }
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        out = (proc.stdout or proc.stderr or "").strip().splitlines()
        version_line = out[0].strip() if out else None
        if proc.returncode == 0:
            return {
                "available": True,
                "path": exe,
                "version": version_line or f"{display_name} available",
                "reason": None,
            }
        return {
            "available": False,
            "path": exe,
            "version": version_line,
            "reason": version_line or f"{display_name} exited with code {proc.returncode}",
        }
    except subprocess.TimeoutExpired:
        return {
            "available": False,
            "path": exe,
            "version": None,
            "reason": f"{display_name} timed out after {timeout}s",
        }
    except Exception as exc:
        return {
            "available": False,
            "path": exe,
            "version": None,
            "reason": f"{type(exc).__name__}: {exc}",
        }


def _probe_pytest() -> Dict[str, Any]:
    """Probe pytest via PATH or current Python interpreter."""
    direct = _probe_cli_tool(["pytest", "--version"], "pytest")
    if direct["available"]:
        return direct
    return _probe_cli_tool([sys.executable, "-m", "pytest", "--version"], "pytest")


def probe_docker_sandbox(sandbox_mode: str) -> Dict[str, Any]:
    """Check whether Docker daemon is reachable and sandbox execution is ready."""
    if sandbox_mode == "off":
        return {
            "available": False,
            "mode": "off",
            "docker_cli": bool(shutil.which("docker")),
            "daemon_running": False,
            "reason": "Sandbox disabled via CODEGEN_SANDBOX=off",
        }

    docker_exe = shutil.which("docker")
    if not docker_exe:
        return {
            "available": False,
            "mode": sandbox_mode,
            "docker_cli": False,
            "daemon_running": False,
            "reason": "Docker CLI not found on PATH",
        }

    try:
        proc = subprocess.run(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            capture_output=True,
            text=True,
            timeout=3,
        )
        if proc.returncode == 0:
            ver = (proc.stdout or "").strip() or "unknown"
            return {
                "available": True,
                "mode": sandbox_mode,
                "docker_cli": True,
                "daemon_running": True,
                "server_version": ver,
                "reason": None,
            }
        err = (proc.stderr or proc.stdout or "").strip().splitlines()
        return {
            "available": False,
            "mode": sandbox_mode,
            "docker_cli": True,
            "daemon_running": False,
            "reason": err[0] if err else "Docker daemon is not reachable",
        }
    except subprocess.TimeoutExpired:
        return {
            "available": False,
            "mode": sandbox_mode,
            "docker_cli": True,
            "daemon_running": False,
            "reason": "Docker daemon check timed out after 3s",
        }
    except Exception as exc:
        return {
            "available": False,
            "mode": sandbox_mode,
            "docker_cli": True,
            "daemon_running": False,
            "reason": f"{type(exc).__name__}: {exc}",
        }


def probe_codegen_status() -> CodegenStatusResponse:
    """Inspect real availability of codegen configuration, validators, and Docker sandbox."""
    cfg = get_codegen_config()
    validators = {
        "git": _probe_cli_tool(["git", "--version"], "git"),
        "ruff": _probe_cli_tool(["ruff", "--version"], "ruff"),
        "eslint": _probe_cli_tool(["eslint", "--version"], "eslint"),
        "mypy": _probe_cli_tool(["mypy", "--version"], "mypy"),
        "pyright": _probe_cli_tool(["pyright", "--version"], "pyright"),
        "tsc": _probe_cli_tool(["tsc", "--version"], "tsc"),
        "pytest": _probe_pytest(),
        "docker": _probe_cli_tool(["docker", "--version"], "docker"),
    }
    sandbox = probe_docker_sandbox(cfg["sandbox"])
    return CodegenStatusResponse(
        enabled=cfg["enabled"],
        config=cfg,
        validators=validators,
        sandbox=sandbox,
    )


@router.get("/codegen/status", response_model=CodegenStatusResponse)
def get_codegen_status():
    """Return codegen configuration, host validator availability, and sandbox status."""
    return probe_codegen_status()


@router.post("/repos/{id}/codegen/context", response_model=RetrievedContext)
def get_repo_codegen_context(id: str, payload: ChangeRequest):
    """Retrieve budgeted, secret-redacted context and analysis facts for a change request."""
    req_text = payload.request.strip()
    if not req_text:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Change request cannot be empty.",
        )

    data_dir = app_config.DATA_DIR
    st = get_result_store(data_dir).get_status(id)
    if st and st.get("status") in ("pending", "running"):
        raise HTTPException(
            status_code=status.HTTP_202_ACCEPTED,
            detail=f"Analysis for '{id}' is still {st.get('status')}.",
        )

    try:
        return retrieve_codegen_context(
            repo_id=id,
            data_dir=data_dir,
            change_request=payload,
        )
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to retrieve codegen context: {exc}",
        )


@router.post("/repos/{id}/codegen/propose", response_model=Proposal)
def propose_repo_codegen_change(id: str, payload: ChangeRequest):
    """Generate a unified diff proposal from repository context and sanity-check it."""
    req_text = payload.request.strip()
    if not req_text:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Change request cannot be empty.",
        )

    data_dir = app_config.DATA_DIR
    st = get_result_store(data_dir).get_status(id)
    if st and st.get("status") in ("pending", "running"):
        raise HTTPException(
            status_code=status.HTTP_202_ACCEPTED,
            detail=f"Analysis for '{id}' is still {st.get('status')}.",
        )

    try:
        return generate_change_proposal(
            repo_id=id,
            data_dir=data_dir,
            change_request=payload,
        )
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to generate codegen proposal: {exc}",
        )


@router.post("/repos/{id}/codegen/proposals/{pid}/validate", response_model=ValidationReport)
def validate_repo_codegen_proposal(id: str, pid: str):
    """Run all isolated validation checks on a stored codegen proposal."""
    data_dir = app_config.DATA_DIR
    try:
        return validate_proposal(repo_id=id, proposal_id=pid, data_dir=data_dir)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to validate codegen proposal: {exc}",
        )


@router.get("/repos/{id}/codegen/proposals", response_model=List[Proposal])
def list_repo_codegen_proposals(id: str):
    """List all stored codegen proposals and their latest validation/review state."""
    try:
        return CodegenStore(app_config.DATA_DIR).list_proposals(id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.get("/repos/{id}/codegen/proposals/{pid}", response_model=Proposal)
def get_repo_codegen_proposal(id: str, pid: str):
    """Retrieve full detail (diff, validation report, revisions, decisions) for a proposal."""
    try:
        proposal = CodegenStore(app_config.DATA_DIR).get_proposal(id, pid)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    if proposal is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Proposal '{pid}' not found for repository '{id}'.",
        )
    return proposal


@router.post("/repos/{id}/codegen/proposals/{pid}/decision", response_model=Proposal)
def decide_repo_codegen_proposal(id: str, pid: str, payload: ReviewDecision):
    """Apply a developer decision (accept, reject, or edit + revalidate) to a proposal."""
    try:
        return handle_review_decision(
            repo_id=id,
            proposal_id=pid,
            decision=payload,
            data_dir=app_config.DATA_DIR,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to process review decision: {exc}",
        )
