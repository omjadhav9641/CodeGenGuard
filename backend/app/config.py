import os
from pathlib import Path
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DATA_DIR = PROJECT_ROOT / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)


_ENV_LOADED = False


def load_project_env(force: bool = False) -> None:
    global _ENV_LOADED
    if _ENV_LOADED and not force:
        return
    env_file = PROJECT_ROOT / ".env"
    if env_file.is_file():
        load_dotenv(env_file, override=False)
    _ENV_LOADED = True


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


def get_postgres_dsn() -> str:
    load_project_env()
    direct = (os.environ.get("DATABASE_URL") or "").strip()
    if direct:
        return direct
    host = os.environ.get("POSTGRES_HOST", "127.0.0.1")
    port = os.environ.get("POSTGRES_PORT", "5432")
    db = os.environ.get("POSTGRES_DB", "codegenguard")
    user = os.environ.get("POSTGRES_USER", "codegenguard")
    pw = os.environ.get("POSTGRES_PASSWORD", "")
    return f"postgresql://{user}:{pw}@{host}:{port}/{db}"


def get_neo4j_settings() -> dict:
    load_project_env()
    return {
        "uri": os.environ.get("NEO4J_URI", "bolt://127.0.0.1:7687"),
        "user": os.environ.get("NEO4J_USER", "neo4j"),
        "password": os.environ.get("NEO4J_PASSWORD", ""),
    }
