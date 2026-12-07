import os
from pathlib import Path
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DATA_DIR = PROJECT_ROOT / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)


def load_project_env() -> None:
    env_file = PROJECT_ROOT / ".env"
    if env_file.is_file():
        load_dotenv(env_file, override=False)


def get_result_store_backend() -> str:
    load_project_env()
    return (os.environ.get("RESULT_STORE") or "json").strip().lower()


def get_graph_store_backend() -> str:
    load_project_env()
    return (os.environ.get("GRAPH_STORE") or "networkx").strip().lower()


def get_vector_store_backend() -> str:
    load_project_env()
    return (os.environ.get("VECTOR_STORE") or "faiss").strip().lower()


def get_parser_backend() -> str:
    load_project_env()
    return (os.environ.get("PARSER") or "ast").strip().lower()
