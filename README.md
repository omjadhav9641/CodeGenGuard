# CodeGenGuard: Multi-Language Codebase Risk, Quality, ML & RAG Engine

**CodeGenGuard** is a static codebase risk-analysis and change-impact platform supporting **Python, JavaScript, TypeScript, Java, and Go**. It combines **Tree-sitter** multi-language parsing (with Python `ast` + `radon` fallback), Git churn/bug-fix analytics, **Neo4j** dependency graphs & Cypher impact traversals (with NetworkX fallback), rule-based code quality detection, temporal ML risk estimation, and an evidence-grounded **PostgreSQL + pgvector** RAG assistant (with JSON + FAISS fallback).

---

## Architecture

```mermaid
flowchart TD
    User["Developer / Next.js UI (localhost:3000)"] --> API["FastAPI Backend (localhost:8001)"]
    API --> Ingest["1. Repo Ingestion (ingest.py)\nGit clone / local path"]
    Ingest --> Metrics["2. AST & Radon Metrics (metrics.py)"]
    Ingest --> GitStats["3. Git History Analytics (gitstats.py)"]
    Metrics --> Graph["4. Dependency Graph & Impact\n(graph.py, neo4j_store.py - Neo4j / NetworkX)"]
    Metrics --> Quality["5. Code Quality & Tech Debt\n(quality.py)"]
    Graph --> Quality
    Metrics --> Risk["6. Heuristic Risk Model (risk.py)"]
    GitStats --> Risk
    Graph --> Risk
    Risk --> ML["7. ML Risk Predictor (ml/)\nLR / RF / XGBoost + joblib"]
    Risk --> RAG["8. Hybrid RAG Assistant (rag/)\nStructured Store/Graph + pgvector / FAISS (all-MiniLM-L6-v2)"]
    Quality --> RAG
    RAG --> LLM["Configurable LLM Provider\n(Gemini / Groq / OpenAI via .env)"]
    API --> Store["PostgreSQL + pgvector & Neo4j (Docker)\nwith JSON/NetworkX/FAISS fallbacks"]
```

### Architecture Highlights
- **Hybrid Storage & Selectable Fallbacks:** Controlled via `.env` flags:
  - `RESULT_STORE=postgres|json` (`PostgresResultStore` / `JsonResultStore`)
  - `GRAPH_STORE=neo4j|networkx` (`Neo4jGraphStore` / `NetworkxGraphStore`)
  - `VECTOR_STORE=pgvector|faiss` (`PgvectorVectorStore` HNSW / `FaissVectorStore`)
  - `PARSER=treesitter|ast` (`TreeSitterParser` multi-language / `PythonAstParser`)
- **Lightweight Docker Databases:** `docker-compose.yml` runs only `pgvector/pgvector:pg16` (512 MB limit) and `neo4j:5-community` (896 MB limit); FastAPI and Next.js run natively for low laptop overhead.
- **Read-Only Static Analysis:** Analyzed repositories are parsed statically and **never executed**.
- **Configurable LLM Provider:** Controlled via `.env` (`LLM_PROVIDER`, `LLM_API_KEY`, `LLM_MODEL`); no keys are hardcoded or committed.

---

## Project Structure

```
CodeGen/
├── backend/
│   ├── app/
│   │   ├── ingest.py         # Git clone & multi-language file discovery
│   │   ├── metrics.py        # Parser-backed metrics orchestration
│   │   ├── parsers/          # CodeParser interface: TreeSitterParser (Py/JS/TS/Java/Go) & PythonAstParser
│   │   ├── storage/          # ResultStore, GraphStore, VectorStore (Postgres/pgvector, Neo4j, JSON/NX/FAISS)
│   │   ├── gitstats.py       # Git log commit/churn/bug-fix analytics
│   │   ├── graph.py          # Multi-language import graph, PageRank, circular dependencies
│   │   ├── impact.py         # Multi-hop ancestor blast-radius traversal
│   │   ├── risk.py           # Normalized heuristic risk score & explanations
│   │   ├── quality.py        # Code smells & rule-based technical debt indicator
│   │   ├── ml/               # Temporal snapshot dataset builder, model benchmark & joblib predictor
│   │   ├── rag/              # Secret redaction, AST/docs chunking, pgvector/FAISS retrieval & LLM client
│   │   └── main.py           # FastAPI application + /health/databases endpoint
│   └── tests/                # Pytest test suite (storage, Docker, Neo4j, pgvector, Tree-sitter, ML, RAG)
├── docker-compose.yml        # PostgreSQL+pgvector & Neo4j database containers
├── docker/postgres/init.sql  # Enables pgvector extension on first start
├── frontend/                 # Next.js (TypeScript, Tailwind CSS, Cytoscape.js, Recharts)
├── scripts/
│   ├── evaluate_impact.py    # Co-change precision, recall & top-K hit rate evaluation
│   ├── evaluate_rag.py       # 20-question RAG citation & grounding evaluation
│   ├── evaluate_performance.py # Stage-by-stage timing benchmark across 3 repo sizes
│   └── test_run.py
├── docs/
│   └── EVALUATION.md         # Real measured evaluation tables
├── data/                     # Cloned repos, JSON outputs, ML experiments & FAISS indices
├── .env.example              # Environment variable template for LLM_PROVIDER / LLM_API_KEY
└── requirements.txt
```

---

## Setup & Run Commands

### 1. Database Containers (Docker) & Backend Setup
```bash
cp .env.example .env   # Set local PostgreSQL/Neo4j passwords and optional LLM_API_KEY
docker compose up -d --wait
pip install -r requirements.txt
```

Optionally migrate existing `data/` JSON artifacts into PostgreSQL & Neo4j:
```bash
python -m backend.app.storage.migrate
```

Run the backend test suite:
```bash
python -m pytest backend/tests/ -v
```

Start the FastAPI server (port `8001` avoids Windows port `8000` conflicts):
```bash
cd backend
uvicorn app.main:app --host 0.0.0.0 --port 8001
```

### 2. Frontend Setup
```bash
cd frontend
npm install
npm run dev
```
Ensure `frontend/.env.local` has `NEXT_PUBLIC_API_URL=http://localhost:8001` (matching your backend port), then open **[http://localhost:3000](http://localhost:3000)**.

### 3. ML Training & Evaluation Scripts
Run temporal ML training (creates `data/experiments/best_risk_model.joblib` and `data/experiments/results.json`):
```bash
python -c "from pathlib import Path; from backend.app.ml.train import run_training_pipeline; run_training_pipeline(Path('data'), ['pallets_flask', 'psf_requests', 'pallets_click'], 'encode_starlette')"
```

Run evaluation benchmarks (see [docs/EVALUATION.md](docs/EVALUATION.md) for measured results):
```bash
python scripts/evaluate_impact.py --repos pallets_click pallets_flask psf_requests
python scripts/evaluate_rag.py --repo pallets_flask
python scripts/evaluate_performance.py --repos bottlepy_bottle pallets_flask Python-World_python-mini-projects
```

---

## API Endpoints Reference

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/health` | Server health check |
| `GET` | `/health/databases` | Active backends plus live PostgreSQL+pgvector and Neo4j status |
| `POST` | `/analyze` | Queue repository ingestion & analysis (`{"repo": "<url or path>"}`) |
| `GET` | `/repos` | List analyzed repositories and status |
| `GET` | `/repos/{id}/status` | Poll background job status |
| `GET` | `/repos/{id}/overview` | Repo summary, complexity distribution & commits over time |
| `GET` | `/repos/{id}/files` | Per-file AST metrics, git stats, graph metrics & heuristic risk |
| `GET` | `/repos/{id}/graph` | Dependency graph nodes, edges & circular components |
| `GET` | `/repos/{id}/impact?file=<path>&depth=3` | Direct & indirect dependents with dependency paths |
| `GET` | `/repos/{id}/quality` | Detected code smells & rule-based technical debt indicator |
| `GET` | `/repos/{id}/risk-ml` | ML 90-day bug-fix probability estimates (or clear message if untrained) |
| `GET` | `/ml/experiments` | Temporal & unseen-repo ML benchmark comparison (`results.json`) |
| `POST` | `/repos/{id}/ask` | Hybrid structured/FAISS RAG assistant (`{"question": "..."}`) |

---

## ML Labeling Method & Heuristic Risk Formulation

### Heuristic Risk Score
$$\text{Risk Score} = 0.30 \cdot C_{\text{norm}} + 0.25 \cdot Ch_{\text{norm}} + 0.20 \cdot D_{\text{norm}} + 0.15 \cdot B_{\text{norm}} + 0.10 \cdot A_{\text{norm}}$$
Each factor (`cc_max`, `churn`, `in_degree`, `bug_fix_commits`, `contributor_count`) is min-max normalized to $[0, 1]$ per repository (`High >= 0.66`, `Medium >= 0.33`, `Low < 0.33`).

### ML Snapshot Labeling (`backend/app/ml/dataset.py`)
At historical snapshot dates $T$, features (`loc`, `cc_avg`, `cc_max`, `churn`, `commit_count`, `contributors`, `age_days`, `bug_fix_commits`, `in_degree`, `out_degree`, `pagerank`) are computed **only from commits at or before $T$**. The binary target label is `1` if the file received a commit whose subject matches `\b(fix(es|ed|ing)?|bugs?|patch(es|ed)?|errors?|issues?)\b` within `(T, T + 90 days]`, and `0` otherwise. Train/test splits are strictly chronological per repository with a `>= 90-day` embargo to prevent label leakage.

---

## Documented Limitations

1. **Supported Languages (`PARSER=treesitter`):** Tree-sitter parsing supports Python, JavaScript/JSX, TypeScript/TSX, Java, and Go; `PARSER=ast` restricts analysis to Python files only. Missing-docstring quality ratios are currently evaluated on Python AST docstrings.
2. **Static Analysis Only:** Analyzed repositories are never executed; dynamic imports (e.g., `importlib.import_module(...)`, `__import__(...)`) and runtime dependency injection are not resolved.
3. **Noisy Bug-Fix Labels:** Labeling future 90-day bug fixes via commit-message keywords (`fix`, `bug`, `patch`, `error`, `issue`) misses silent bug fixes without keywords and can mislabel documentation/test tweaks or refactors containing those words.
4. **Heuristic vs. ML Trade-Offs:** The heuristic score normalizes metrics within each repository, whereas ML models trained on raw LOC/churn/age can experience distribution shift across repositories of different ages and sizes (`results.json` shows Graph+Git features help unseen-repo ROC-AUC, while the heuristic baseline remains competitive). ML probabilities are statistical estimates, not guarantees.
5. **LLM Limitations:** Even with strict evidence-only prompting, secret redaction, and chunk truncation, external LLMs can still misinterpret code snippets, omit nuance, or produce imperfect summaries; always verify cited `file:lines` sources directly.
