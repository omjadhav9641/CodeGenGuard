# CodeGenGuard: Local Codebase Risk, Quality, ML & RAG Engine

**CodeGenGuard** is a local-first static analysis and change-impact platform for Python repositories. It combines AST syntax parsing, Radon cyclomatic complexity, Git churn/bug-fix analytics, NetworkX dependency graphs, rule-based code quality detection, temporal ML risk estimation, and an evidence-grounded RAG assistant.

---

## Architecture

```mermaid
flowchart TD
    User["Developer / Next.js UI (localhost:3000)"] --> API["FastAPI Backend (localhost:8001)"]
    API --> Ingest["1. Repo Ingestion (ingest.py)\nGit clone / local path"]
    Ingest --> Metrics["2. AST & Radon Metrics (metrics.py)"]
    Ingest --> GitStats["3. Git History Analytics (gitstats.py)"]
    Metrics --> Graph["4. Dependency Graph & Impact\n(graph.py, impact.py - NetworkX)"]
    Metrics --> Quality["5. Code Quality & Tech Debt\n(quality.py)"]
    Graph --> Quality
    Metrics --> Risk["6. Heuristic Risk Model (risk.py)"]
    GitStats --> Risk
    Graph --> Risk
    Risk --> ML["7. ML Risk Predictor (ml/)\nLR / RF / XGBoost + joblib"]
    Risk --> RAG["8. Hybrid RAG Assistant (rag/)\nStructured JSON/Graph + FAISS (all-MiniLM-L6-v2)"]
    Quality --> RAG
    RAG --> LLM["Configurable LLM Provider\n(Gemini / Groq / OpenAI via .env)"]
    API --> Store["Local JSON, joblib & FAISS Storage (data/)"]
```

### Hard Constraints Followed
- **No Neo4j, PostgreSQL, pgvector, or Docker:** Everything is persisted locally in `data/<repo_id>/` (`.json`, `.joblib`, and FAISS index files).
- **Read-Only Static Analysis:** Analyzed repositories are parsed via Python `ast` and `radon` and are **never executed**.
- **Configurable LLM Provider:** Controlled via `.env` (`LLM_PROVIDER`, `LLM_API_KEY`, `LLM_MODEL`); no keys are hardcoded.

---

## Project Structure

```
CodeGen/
├── backend/
│   ├── app/
│   │   ├── ingest.py         # Git clone (with Windows schannel/OpenSSL TLS handling) & file discovery
│   │   ├── metrics.py        # AST & Radon complexity metrics
│   │   ├── gitstats.py       # Git log commit/churn/bug-fix analytics
│   │   ├── graph.py          # NetworkX import graph, PageRank, circular dependencies
│   │   ├── impact.py         # Multi-hop ancestor blast-radius traversal
│   │   ├── risk.py           # Normalized heuristic risk score & explanations
│   │   ├── quality.py        # Code smells & rule-based technical debt indicator
│   │   ├── ml/               # Temporal snapshot dataset builder, model benchmark & joblib predictor
│   │   ├── rag/              # Secret redaction, AST/docs chunking, FAISS store, classifier & LLM client
│   │   └── main.py           # FastAPI application
│   └── tests/                # Pytest test suite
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

### 1. Backend Setup
```bash
pip install -r requirements.txt
cp .env.example .env   # Optional: set LLM_PROVIDER, LLM_API_KEY, LLM_MODEL for RAG prose synthesis
```

Run the backend unit tests:
```bash
python -m pytest backend/tests/ -v
```

Start the FastAPI server (use `--port 8001` if port `8000` is occupied):
```bash
cd backend
uvicorn app.main:app --reload --port 8001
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

1. **Python Only:** Ingestion, AST chunking, code smells, and import graph resolution support Python (`.py`) files only.
2. **Static Analysis Only:** Analyzed repositories are never executed; dynamic imports (e.g., `importlib.import_module(...)`, `__import__(...)`) and runtime dependency injection are not resolved.
3. **Noisy Bug-Fix Labels:** Labeling future 90-day bug fixes via commit-message keywords (`fix`, `bug`, `patch`, `error`, `issue`) misses silent bug fixes without keywords and can mislabel documentation/test tweaks or refactors containing those words.
4. **Heuristic vs. ML Trade-Offs:** The heuristic score normalizes metrics within each repository, whereas ML models trained on raw LOC/churn/age can experience distribution shift across repositories of different ages and sizes (`results.json` shows Graph+Git features help unseen-repo ROC-AUC, while the heuristic baseline remains competitive). ML probabilities are statistical estimates, not guarantees.
5. **LLM Limitations:** Even with strict evidence-only prompting, secret redaction, and chunk truncation, external LLMs can still misinterpret code snippets, omit nuance, or produce imperfect summaries; always verify cited `file:lines` sources directly.
