# CodeGenGuard: Optional Code Generation & Validation Module

The Code Generation & Validation module is an **optional** extension (`CODEGEN_ENABLED=false` by default) that uses CodeGenGuard's existing AST/Tree-sitter parsing, dependency graph, blast-radius analysis, Git history, code-quality engine, and RAG retrieval to help a developer propose, validate, and review code changes.

---

## How It Works

1. **Feature Flag & Status (`GET /codegen/status`)**
   - Controlled by `CODEGEN_ENABLED` (`false` by default). When disabled, the router is not mounted in FastAPI and the UI hides the module, leaving all core behavior identical.
   - Reports real host availability of `git`, `ruff`, `eslint`, `mypy`, `pyright`, `tsc`, `pytest`, `docker`, and Docker sandbox readiness.

2. **Context Retrieval (`POST /repos/{id}/codegen/context`)**
   - Reads existing `ResultStore`, `GraphStore`, and `VectorStore` artifacts (never builds or mutates core indexes).
   - Retrieves target/mentioned/vector-matched files, redacted top-of-file headers & function/class snippets, direct and transitive dependents (blast radius), related test files (by import graph and naming), coding style hints, risk scores, quality smells, and Git churn stats within a character budget (`12,000` chars default).
   - Redacts secrets via `backend/app/rag/safety.py` (`redact_secrets`) before any LLM call.

3. **Proposal Generation (`POST /repos/{id}/codegen/propose`)**
   - Calls the configured LLM provider via `backend/app/rag/llm.py` (`get_llm_config`, `call_llm_with_system`) with a strict JSON + unified-diff prompt.
   - Enforces path, binary, secret, file-count (`CODEGEN_MAX_FILES=5`), and diff-size (`CODEGEN_MAX_DIFF_LINES=500`) rules, then dry-runs `git apply --check` on a throwaway workspace copy.
   - Runs up to **2 automatic repair attempts** feeding back exact parse/safety/apply errors and records every attempt under `data/<repo_id>/codegen/proposals/`.

4. **Isolated Validation Engine (`POST /repos/{id}/codegen/proposals/{pid}/validate`)**
   - Applies the patch ONLY to a temporary workspace copy and runs 7 isolated checks:
     1. `patch_apply`: Safety checks + `git apply --check` + apply to temp copy.
     2. `syntax`: Re-parses changed files with existing `ast` / `treesitter` parsers.
     3. `lint`: Runs host `ruff` (Python) or `eslint` (JS/TS) only if installed/configured; else `skipped`.
     4. `static_analysis`: Re-runs `quality.py` on baseline vs patched workspace for `.py` files; reports new/resolved smells and fails on new High-severity smells.
     5. `impact_risk`: Re-runs `graph.py`, `impact.py`, and `risk.py` on the patched workspace; reports added/removed edges, new circular cycles, complexity/risk deltas, and blast radius.
     6. `type_check`: Runs `mypy` / `tsc` **strictly inside the Docker sandbox** when project config + sandbox are available; else `skipped`.
     7. `tests`: Runs only related test files **strictly inside the Docker sandbox**; reports pass/fail counts or `skipped` if the sandbox is unavailable or repo dependencies are missing in the offline container.
   - Overall summary is strictly `"all executed checks passed"`, `"some checks failed"`, or `"some checks skipped"` — never `"safe"` or `"correct"`.

5. **Developer Review (`POST /repos/{id}/codegen/proposals/{pid}/decision`)**
   - **Edit**: Developer edits the unified diff -> re-checked and re-validated as a new revision (history preserved).
   - **Reject**: Marks rejected and logs decision in `data/<repo_id>/codegen/decisions.json`.
   - **Accept**: Exports `.patch` and `_summary.md` under `data/<repo_id>/codegen/exports/`, and optionally commits a local branch `codegenguard/<pid>-r<rev>` in an isolated copy of the repo. Never pushes to any remote and never modifies the original analyzed clone unless `apply_to_working_copy=true` is explicitly confirmed.

---

## Safety Model & Docker Sandbox

- **No silent repo mutation:** Original analyzed clones under `data/repos/<id>` are never modified by generation or validation.
- **No network in sandbox:** `docker run --rm --network=none --read-only --cap-drop=ALL --security-opt=no-new-privileges --cpus=1.0 --memory=512m --pids-limit=128 --tmpfs=/tmp:rw,noexec,nosuid,size=128m ...`
- **Building optional sandbox images:**
  ```bash
  docker build -f docker/sandbox/Dockerfile.python -t codegenguard-sandbox-py:latest docker/sandbox
  docker build -f docker/sandbox/Dockerfile.node -t codegenguard-sandbox-node:latest docker/sandbox
  ```
- **Permanent UI notice:** *"Passing checks does not guarantee the code is correct or secure. Review before using."*

---

## Configuration (`.env`)

| Variable | Default | Purpose |
|---|---|---|
| `CODEGEN_ENABLED` | `false` | Enables `/codegen/*` routes and UI tab |
| `CODEGEN_MAX_FILES` | `5` | Max files a single diff may touch |
| `CODEGEN_MAX_DIFF_LINES` | `500` | Max added + removed lines per diff |
| `CODEGEN_SANDBOX` | `docker` | `docker` (sandboxed execution) or `off` |
| `CODEGEN_CHECK_TIMEOUT_SEC` | `60` | Per-validator timeout in seconds |

---

## Limitations

- **Generated code can still be wrong or insecure even if all checks pass.**
- **Test and type-check execution depends on a runnable Docker sandbox and offline-available dependencies.** Repositories requiring third-party runtime packages not present in the sandbox image report `tests: skipped`.
- **Static analysis (`quality.py`) AST smell rules currently cover Python (`.py`) files only**; non-Python patches skip `static_analysis` while still running `syntax` and `impact_risk`.
- **Lint (`ruff` / `eslint`) only runs when the tool is installed and configured**; otherwise it reports `skipped` with the reason.
