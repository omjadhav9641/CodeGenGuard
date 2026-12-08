<div align="center">

<!-- Optional: put a logo at docs/assets/logo.png (about 120px wide) -->
<!-- <img src="docs/assets/logo.png" width="110" alt="CodeGenGuard logo" /> -->

# 🛡️ CodeGenGuard

### Know what breaks **before** you merge.

**AI-powered codebase risk analysis, change-impact prediction and evidence-grounded Q&A for real repositories.**

<br />

![Python](https://img.shields.io/badge/Python-3.11+-3776AB?style=for-the-badge&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-000000?style=for-the-badge&logo=nextdotjs&logoColor=white)
![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?style=for-the-badge&logo=typescript&logoColor=white)
![Neo4j](https://img.shields.io/badge/Neo4j-008CC1?style=for-the-badge&logo=neo4j&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?style=for-the-badge&logo=postgresql&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-2496ED?style=for-the-badge&logo=docker&logoColor=white)

[**Overview**](#-overview) ·
[**Problem & Solution**](#-the-problem--our-solution) ·
[**Screenshots**](#-screenshots) ·
[**Features**](#-features) ·
[**Architecture**](#-architecture) ·
[**Quick Start**](#-quick-start) ·
[**Roadmap**](#-roadmap)

</div>

<br />

---

## ✨ Overview

**CodeGenGuard** analyzes any GitHub or local repository and turns raw code and Git history into **clear, explainable engineering insight**:

> *Which files are risky? What will break if I change this one? Why?*

It combines **Tree-sitter parsing**, **Git churn and bug-fix analytics**, a **Neo4j dependency graph**, **rule-based code-quality detection**, a **temporal ML risk model**, and a **RAG assistant (PostgreSQL + pgvector)** that answers questions using real evidence from your code, with file paths and line numbers.

Supports **Python · JavaScript · TypeScript · Java · Go**.

> 🎓 Final-year engineering project, B.E. Information Technology, Amrutvahini College of Engineering, Sangamner (2026–27).

---

## 🎯 The Problem & Our Solution

<table>
<tr>
<td width="50%" valign="top">

### 😵 The Problem

Developers working on large or unfamiliar codebases struggle to:

- 🔍 **Understand** how thousands of files connect
- 💥 **Predict** what a change will break
- 🐛 **Spot** the files most likely to cause bugs
- 🕰️ **Use** Git history, which is hard to read in raw form
- 🤖 **Trust** AI assistants that lack real repository context

Existing tools solve one piece each (static analysis, Git stats, graphs, chat). No single tool ties them together with evidence.

</td>
<td width="50%" valign="top">

### 💡 Our Solution

One platform that connects the full picture:

- 🧩 **Parse** code into files, classes, functions and imports
- 🕸️ **Graph** dependencies and compute the *blast radius* of any change
- 📈 **Score** risk from complexity, churn, dependents and bug-fix history
- 🧪 **Learn** risk with ML, compared against a heuristic baseline
- 💬 **Ask** questions and get **grounded answers with sources**, not guesses

Everything is shown in one interactive dashboard (light and dark themes).

</td>
</tr>
</table>

---

## 📸 Screenshots

<div align="center">

### 🏠 Home: analyze any repository
<img src="docs/screenshots/home-dark.png" alt="Home page, dark theme" width="92%" />

<br /><br />

### 📊 Overview: complexity, history and top risky files
<img src="docs/screenshots/overview-dark.png" alt="Repository overview, dark theme" width="92%" />

<br /><br />

| 🛡️ Risk Table | 🕸️ Graph & Impact |
|:---:|:---:|
| <img src="docs/screenshots/risk-table.png" alt="Risk table" width="100%" /> | <img src="docs/screenshots/graph-impact.png" alt="Dependency graph and impact analysis" width="100%" /> |
| **Explainable risk per file** | **Blast radius with evidence paths** |

| 🧹 Code Quality | 🧠 ML Risk |
|:---:|:---:|
| <img src="docs/screenshots/code-quality.png" alt="Code quality findings" width="100%" /> | <img src="docs/screenshots/ml-risk.png" alt="ML model comparison" width="100%" /> |
| **Smells and technical-debt indicators** | **Heuristic vs ML comparison** |

### 🤖 AI Assistant: answers with sources
<img src="docs/screenshots/ai-assistant.png" alt="AI assistant with cited sources" width="92%" />

### 🌗 Light & Dark themes

<table>
<tr>
<td align="center"><b>☀️ Light</b><br /><img src="docs/screenshots/home-light.png" alt="Light theme" width="100%" /></td>
<td align="center"><b>🌙 Dark</b><br /><img src="docs/screenshots/home-dark.png" alt="Dark theme" width="100%" /></td>
</tr>
</table>

</div>

---

## 🚀 Features

| | Feature | What it gives you |
|---|---|---|
| 🧩 | **Multi-language parsing** | Tree-sitter extracts files, classes, functions, imports, calls and inheritance for Python, JS, TS, Java and Go (Python `ast` + `radon` as fallback) |
| 📏 | **Code metrics** | LOC, cyclomatic complexity (avg and peak), function/class counts, import counts |
| 🕰️ | **Git analytics** | Commits, churn, contributors, file age, recent activity, **bug-fix commit detection** |
| 🕸️ | **Dependency graph** | Neo4j graph with Cypher traversals (NetworkX fallback), PageRank and circular-dependency detection |
| 💥 | **Change-impact analysis** | Direct and indirect dependents with the **import path as evidence** |
| 🛡️ | **Explainable risk score** | Transparent heuristic score with per-factor breakdown (*why* a file is risky) |
| 🧠 | **Temporal ML risk model** | Leakage-free temporal split; compares heuristic vs metrics-only vs metrics+Git vs metrics+Git+graph |
| 🧹 | **Code-quality engine** | Long functions, large classes, deep nesting, too many parameters, duplicates, missing docstrings |
| 💬 | **RAG assistant** | PostgreSQL + pgvector retrieval, answers cite **file path + line range** (JSON + FAISS fallback) |
| 🎨 | **Modern dashboard** | Next.js UI, light and dark themes, command palette (`Ctrl K`), charts, interactive graph |

---

## 🏗️ Architecture

```mermaid
flowchart TD
    U["👩‍💻 Developer<br/>Next.js UI · localhost:3000"] --> A["⚡ FastAPI Backend<br/>localhost:8001"]

    A --> I["📥 Ingestion<br/>GitHub URL / local path"]
    I --> P["🧩 Tree-sitter Parser<br/>(ast + radon fallback)"]
    I --> G["🕰️ Git Analyzer<br/>churn · bug-fix · authors"]

    P --> M["📏 Metrics & Quality Engine"]
    P --> D["🕸️ Dependency Graph"]
    G --> R
    M --> R["🛡️ Risk Engine<br/>heuristic + temporal ML"]
    D --> R
    D --> X["💥 Change-Impact Engine"]

    D --- N[("Neo4j<br/>NetworkX fallback")]
    M --- PG[("PostgreSQL<br/>JSON fallback")]
    R --- PG

    P --> E["🔎 Chunk + Embed<br/>MiniLM"]
    E --- V[("pgvector<br/>FAISS fallback")]
    V --> L["🤖 RAG + LLM<br/>grounded answers"]
    R --> L
    X --> L

    R --> A
    X --> A
    L --> A
```

**Design principle:** every storage and parsing layer sits behind an interface with a **fallback implementation**, so the app keeps working even if a database is offline.

---

## 🧰 Tech Stack

| Layer | Technology |
|---|---|
| **Frontend** | Next.js · TypeScript · Tailwind CSS · shadcn/ui · recharts · force-graph |
| **Backend** | Python 3.11+ · FastAPI · Uvicorn |
| **Parsing** | Tree-sitter (primary) · Python `ast` + `radon` (fallback) |
| **Graph** | Neo4j + Cypher (primary) · NetworkX (fallback and algorithms) |
| **Database** | PostgreSQL + pgvector (primary) · JSON + FAISS (fallback) |
| **ML** | scikit-learn · XGBoost · joblib |
| **RAG** | sentence-transformers (MiniLM) · configurable LLM provider |
| **DevOps** | Docker Compose (databases) · Git · pytest |

---

## ⚡ Quick Start

### Prerequisites
Python 3.11+ · Node.js 18+ · Git · Docker Desktop (for Neo4j and PostgreSQL)

```bash
# 1. Clone
git clone https://github.com/<your-username>/CodeGenGuard.git
cd CodeGenGuard

# 2. Configure environment
cp .env.example .env          # then edit values (DB passwords, LLM key)

# 3. Start the databases (Neo4j + PostgreSQL/pgvector)
docker compose up -d

# 4. Backend
cd backend
python -m venv .venv
source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8001

# 5. Frontend (new terminal)
cd frontend
npm install
npm run dev                   # → http://localhost:3000
```

Then open **http://localhost:3000**, paste a repository URL such as `https://github.com/pallets/click`, and click **Analyze Codebase**.

> 💡 **No Docker?** Set the fallback backends in `.env` and everything still runs locally:
> `RESULT_STORE=json` · `GRAPH_STORE=networkx` · `VECTOR_STORE=faiss` · `PARSER=ast`

<details>
<summary><b>⚙️ Environment variables</b></summary>

| Variable | Values | Purpose |
|---|---|---|
| `RESULT_STORE` | `postgres` / `json` | Where analysis results are stored |
| `GRAPH_STORE` | `neo4j` / `networkx` | Dependency graph backend |
| `VECTOR_STORE` | `pgvector` / `faiss` | RAG vector search backend |
| `PARSER` | `treesitter` / `ast` | Source-code parser |
| `LLM_PROVIDER` / `LLM_API_KEY` / `LLM_MODEL` | provider config | AI assistant and codegen proposals (keys are never committed) |
| `CODEGEN_ENABLED` | `false` / `true` | Enables optional Code Generation & Validation module (`false` by default) |
| `CODEGEN_SANDBOX` | `docker` / `off` | Runs executing checks (`pytest`, `mypy`/`tsc`) only inside Docker sandbox |
| `NEXT_PUBLIC_API_URL` | `http://localhost:8001` | Backend URL used by the frontend |

</details>

<details>
<summary><b>🛠️ Troubleshooting</b></summary>

- **"Failed to fetch" in the UI:** backend not running, wrong `NEXT_PUBLIC_API_URL`, or CORS origin missing.
- **Neo4j auth error:** check `NEO4J_*` values in `.env` match `docker-compose.yml`.
- **pgvector missing:** ensure the `pgvector/pgvector` image is used and the `vector` extension is created.
- **Out of memory:** lower Neo4j heap in `docker-compose.yml` or use the fallback backends.

</details>

---

## 🧮 How the Risk Score Works

Each file is scored from **normalized (0 to 1)** signals, then combined with documented weights:

```
risk = w1·complexity + w2·churn + w3·dependents + w4·bug_fix_commits + w5·contributors
```

| Category | Meaning |
|---|---|
| 🔴 **High** | Prioritize review and testing |
| 🟡 **Medium** | Watch closely when changing |
| 🟢 **Low** | Low immediate concern |

The dashboard shows the **per-factor breakdown**, so every score is explainable. The ML model is evaluated against this heuristic baseline using temporal validation.

> ⚠️ Risk scores are **estimates to guide human review**, not guarantees of defects.

---

## 🔌 API Highlights

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/analyze` | Start analysis of a repository |
| `GET` | `/repos` | List analyzed repositories |
| `GET` | `/repos/{id}/files` | Metrics, Git stats and risk per file |
| `GET` | `/repos/{id}/graph` | Dependency graph for visualization |
| `GET` | `/repos/{id}/impact?file=…` | Change-impact with evidence paths |
| `GET` | `/repos/{id}/quality` | Code-quality findings |
| `GET` | `/repos/{id}/risk-ml` | ML risk estimates |
| `POST` | `/repos/{id}/ask` | Grounded Q&A with sources |
| `GET` | `/health/dependencies` | Status of databases and LLM provider |

Interactive docs: **http://localhost:8001/docs**

---

## 🛠️ Optional Code Generation & Validation (`CODEGEN_ENABLED=true`)

When enabled in `.env`, **CodeGenGuard** adds an isolated Code Generation & Validation tab (`/repos/{id}/codegen`) that uses existing analysis and RAG outputs to propose, validate, and review patches:

- **Context Retrieval (`POST /repos/{id}/codegen/context`):** Assembles budgeted, secret-redacted snippets, dependents/blast-radius, related tests, risk/quality findings, and style hints.
- **Diff Proposal (`POST /repos/{id}/codegen/propose`):** Generates unified diffs (with up to 2 automatic repair attempts) and enforces path, secret, binary, and size guardrails.
- **Isolated Validation (`POST /repos/{id}/codegen/proposals/{pid}/validate`):** Applies patches only to a throwaway copy and runs `patch_apply`, `syntax`, `lint` (`ruff`/`eslint` if installed), `static_analysis` (`quality.py` delta), `impact_risk` (`graph`/`impact`/`risk` delta), and sandboxed `type_check` / `tests` (inside a `--network=none` Docker container when built and running).
- **Explicit Developer Review (`POST /repos/{id}/codegen/proposals/{pid}/decision`):** Supports Accept (exports `.patch`, summary markdown, and optional local branch in a repo copy), Reject, or Edit + Revalidate.

> ⚠️ **Important:** Passing checks does **not** guarantee that generated code is correct or secure. See [docs/CODEGEN.md](docs/CODEGEN.md) for the full safety model and check definitions.

<div align="center">

### 🛠️ Code Generation & Validation: diff viewer and isolated checks
<img src="docs/screenshots/codegen-validation.png" alt="Code Generation and Validation view" width="92%" />

</div>

---

## ⚠️ Limitations

- Static analysis only; dynamic imports, reflection and runtime wiring may be missed.
- Bug-fix labels come from commit-message keywords and can be noisy.
- Impact results are **potentially affected** files, not confirmed failures.
- ML quality depends on repository history and size.
- LLM answers and generated patches are grounded in retrieved evidence but can still be wrong even if validation checks pass.
- Sandboxed test execution depends on a runnable Docker environment and offline-available dependencies; linters/type-checkers only cover what is installed and configured.

---

## 🗺️ Roadmap

- [x] Multi-language parsing with Tree-sitter
- [x] Neo4j dependency graph and Cypher impact queries
- [x] PostgreSQL + pgvector RAG assistant
- [x] Temporal ML risk estimation
- [x] Light and dark dashboard
- [ ] GitHub Pull Request integration (impact on every PR)
- [ ] CI/CD risk gate
- [ ] VS Code extension
- [ ] Graph neural network risk models
- [ ] Cross-repository learning

---

## 🙌 Contributing

Contributions, issues and ideas are welcome. Fork the repo, create a feature branch, run `pytest` and `npm run lint`, then open a pull request.

## 👨‍💻 Author

**Om Jadhav**, B.E. Information Technology, Amrutvahini College of Engineering, Sangamner

<div align="center">

⭐ **If this project helps you, please star the repository.** ⭐

<sub>Built with Python, FastAPI, Next.js, Neo4j and PostgreSQL.</sub>

</div>