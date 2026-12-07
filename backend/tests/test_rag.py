import json
from pathlib import Path
from fastapi.testclient import TestClient
import numpy as np

from backend.app.main import app, DATA_DIR
from backend.app.rag.chunker import chunk_docs_in_repo, chunk_python_file_ast
from backend.app.rag.classifier import classify_question
from backend.app.rag.pipeline import answer_repo_question
from backend.app.rag.safety import prepare_evidence_for_llm, redact_secrets
import backend.app.rag.pipeline as pipeline_mod
import backend.app.rag.vectorstore as vs_mod


def test_secret_redaction_and_truncation():
    sample = (
        'OPENAI_KEY = "sk-proj-1234567890abcdefghijklmnop"\n'
        'GOOGLE_KEY = "AIzaSyD1234567890abcdefghijklmnopq"\n'
        'api_key = "super_secret_token_value_12345"\n'
        + ("x" * 2000)
    )
    redacted = redact_secrets(sample)
    assert "sk-proj-" not in redacted
    assert "AIzaSy" not in redacted
    assert "super_secret_token_value" not in redacted
    assert "[REDACTED_SECRET]" in redacted

    prepared = prepare_evidence_for_llm(
        [{"file": "a.py", "lines": "1-10", "type": "code_function", "text": sample}],
        max_chunk_chars=300,
    )
    assert len(prepared) == 1
    assert len(prepared[0]["text"]) <= 300
    assert "super_secret_token_value" not in prepared[0]["text"]
    assert "[truncated]" in prepared[0]["text"]


def test_question_classifier():
    assert classify_question("What depends on core.py?") == "impact"
    assert classify_question("Are there any circular dependencies?") == "dependency"
    assert classify_question("Why is app.py risky?") == "risk"
    assert classify_question("Which files have the highest complexity?") == "metrics"
    assert classify_question("Which files had the most bug fix commits?") == "git_history"
    assert classify_question("Where is authentication implemented?") == "code_search"


def test_ast_chunking_and_docs(tmp_path):
    code = (
        "class AuthService:\n"
        "    def login(self, user):\n"
        "        return bool(user)\n\n"
        "def helper_fn(x):\n"
        "    return x * 2\n"
    )
    py_file = tmp_path / "auth.py"
    py_file.write_text(code, encoding="utf-8")
    (tmp_path / "README.md").write_text("# Demo\nAuthentication guide.\n", encoding="utf-8")

    chunks = chunk_python_file_ast(py_file, "auth.py")
    assert len(chunks) == 2
    assert chunks[0]["symbol"] == "AuthService"
    assert chunks[0]["lines"] == "1-3"
    assert chunks[1]["symbol"] == "helper_fn"
    assert chunks[1]["lines"] == "5-6"

    doc_chunks = chunk_docs_in_repo(tmp_path)
    assert len(doc_chunks) == 1
    assert doc_chunks[0]["file"] == "README.md"
    assert doc_chunks[0]["type"] == "docs"


def test_structured_question_answers_without_embeddings(tmp_path, monkeypatch):
    # Ensure vectorstore is NOT called for structured questions
    def _fail_if_called(*args, **kwargs):
        raise AssertionError("Embeddings/vectorstore should not be invoked for structured questions")

    monkeypatch.setattr(pipeline_mod, "build_or_load_vector_store", _fail_if_called)
    monkeypatch.delenv("LLM_API_KEY", raising=False)

    repo_id = "demo_repo"
    r_dir = tmp_path / repo_id
    r_dir.mkdir(parents=True)
    (r_dir / "risk.json").write_text(
        json.dumps(
            [
                {
                    "file": "app.py",
                    "loc": 120,
                    "cc_max": 15,
                    "cc_avg": 5.0,
                    "num_functions": 4,
                    "num_classes": 1,
                    "num_imports": 3,
                    "commit_count": 10,
                    "churn": 200,
                    "bug_fix_commits": 3,
                    "contributor_count": 2,
                    "in_degree": 2,
                    "out_degree": 1,
                    "pagerank": 0.4,
                    "risk_score": 0.81,
                    "risk_category": "High",
                    "risk_factors": {},
                    "explanation": "High complexity and churn.",
                }
            ]
        ),
        encoding="utf-8",
    )

    res = answer_repo_question(
        repo_id=repo_id,
        repo_path=None,
        data_dir=tmp_path,
        question="Which files have highest complexity?",
    )
    assert res["question_type"] == "metrics"
    assert res["retrieval_mode"] == "structured_json_graph"
    assert res["sources"][0]["file"] == "app.py"
    assert "cc_max=15" in res["evidence_used"][0]["text"]


def test_semantic_vector_search_with_mocked_embedder(tmp_path, monkeypatch):
    repo_id = "sem_repo"
    repo_src = tmp_path / "repos" / repo_id
    repo_src.mkdir(parents=True)
    (repo_src / "auth.py").write_text(
        "def authenticate_token(token):\n    return token == 'valid'\n",
        encoding="utf-8",
    )
    (repo_src / "math_utils.py").write_text(
        "def add_numbers(a, b):\n    return a + b\n",
        encoding="utf-8",
    )
    (tmp_path / repo_id).mkdir(parents=True)
    (tmp_path / repo_id / "risk.json").write_text("[]", encoding="utf-8")

    class FakeEmbedder:
        def encode(self, texts, **kwargs):
            vecs = []
            for t in texts:
                tl = t.lower()
                v = np.array(
                    [
                        1.0 if ("auth" in tl or "token" in tl) else 0.0,
                        1.0 if ("add" in tl or "math" in tl) else 0.0,
                        0.1,
                    ],
                    dtype=np.float32,
                )
                v /= np.linalg.norm(v)
                vecs.append(v)
            return np.vstack(vecs)

    monkeypatch.setattr(vs_mod, "get_embedder", lambda: FakeEmbedder())
    monkeypatch.delenv("LLM_API_KEY", raising=False)

    res = answer_repo_question(
        repo_id=repo_id,
        repo_path=repo_src,
        data_dir=tmp_path,
        question="Where is authentication implemented?",
    )
    assert res["question_type"] == "code_search"
    assert res["retrieval_mode"] == "vector_search"
    assert (tmp_path / repo_id / "vectors" / "index.faiss").is_file()
    assert res["sources"][0]["file"] == "auth.py"


def test_ask_endpoint_validation_and_existing_repo(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    client = TestClient(app)

    bad = client.post("/repos/pallets_click/ask", json={"question": "   "})
    assert bad.status_code == 400

    missing = client.post("/repos/non_existent_99999/ask", json={"question": "What is risky?"})
    assert missing.status_code == 404

    if (DATA_DIR / "pallets_click" / "risk.json").is_file():
        ok = client.post(
            "/repos/pallets_click/ask",
            json={"question": "Which files have the highest risk?"},
        )
        assert ok.status_code == 200
        body = ok.json()
        assert "answer" in body and "sources" in body and "evidence_used" in body
        assert len(body["sources"]) > 0
