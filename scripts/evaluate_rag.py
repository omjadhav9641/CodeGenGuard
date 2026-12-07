import argparse
import json
from pathlib import Path
import re
import sys
from typing import Any, Dict, List

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.rag.pipeline import answer_repo_question

# 20 ground-truth evaluation questions for pallets_flask covering all 6 question categories
FLASK_EVAL_QUESTIONS: List[Dict[str, Any]] = [
    {
        "id": 1,
        "question": "Which files have the highest risk?",
        "expected_type": "risk",
        "expected_sources": ["src/flask/app.py"],
    },
    {
        "id": 2,
        "question": "Why is src/flask/app.py risky?",
        "expected_type": "risk",
        "expected_sources": ["src/flask/app.py"],
    },
    {
        "id": 3,
        "question": "Why is src/flask/sansio/app.py risky?",
        "expected_type": "risk",
        "expected_sources": ["src/flask/sansio/app.py"],
    },
    {
        "id": 4,
        "question": "What depends on src/flask/app.py?",
        "expected_type": "impact",
        "expected_sources": ["src/flask/app.py"],
    },
    {
        "id": 5,
        "question": "What is the blast radius of src/flask/globals.py?",
        "expected_type": "impact",
        "expected_sources": ["src/flask/globals.py"],
    },
    {
        "id": 6,
        "question": "What depends on src/flask/helpers.py?",
        "expected_type": "impact",
        "expected_sources": ["src/flask/helpers.py"],
    },
    {
        "id": 7,
        "question": "What breaks if src/flask/wrappers.py changes?",
        "expected_type": "impact",
        "expected_sources": ["src/flask/wrappers.py"],
    },
    {
        "id": 8,
        "question": "Are there any circular dependencies?",
        "expected_type": "dependency",
        "expected_sources": ["src/flask/"],
    },
    {
        "id": 9,
        "question": "What does src/flask/cli.py import?",
        "expected_type": "dependency",
        "expected_sources": ["src/flask/cli.py"],
    },
    {
        "id": 10,
        "question": "Who imports src/flask/ctx.py?",
        "expected_type": "dependency",
        "expected_sources": ["src/flask/ctx.py"],
    },
    {
        "id": 11,
        "question": "Which files have the highest complexity?",
        "expected_type": "metrics",
        "expected_sources": ["tests/test_basic.py", "src/flask/app.py"],
    },
    {
        "id": 12,
        "question": "Which file has the most lines (largest LOC)?",
        "expected_type": "metrics",
        "expected_sources": ["src/flask/app.py"],
    },
    {
        "id": 13,
        "question": "What are the code quality smells in src/flask/app.py?",
        "expected_type": "metrics",
        "expected_sources": ["src/flask/app.py"],
    },
    {
        "id": 14,
        "question": "What is the code quality and technical debt summary?",
        "expected_type": "metrics",
        "expected_sources": ["src/flask/app.py"],
    },
    {
        "id": 15,
        "question": "Which files have the highest code churn?",
        "expected_type": "git_history",
        "expected_sources": ["src/flask/app.py"],
    },
    {
        "id": 16,
        "question": "Which files had the most bug fix commits?",
        "expected_type": "git_history",
        "expected_sources": ["src/flask/app.py"],
    },
    {
        "id": 17,
        "question": "Which file has the most commits in git history?",
        "expected_type": "git_history",
        "expected_sources": ["src/flask/app.py"],
    },
    {
        "id": 18,
        "question": "Where are session cookies and SecureCookieSessionInterface implemented?",
        "expected_type": "code_search",
        "expected_sources": ["src/flask/sessions.py"],
    },
    {
        "id": 19,
        "question": "Where is Blueprint registration and URL prefix handling implemented?",
        "expected_type": "code_search",
        "expected_sources": ["src/flask/sansio/blueprints.py", "src/flask/blueprints.py"],
    },
    {
        "id": 20,
        "question": "Where is Flask CLI command runner and ScriptInfo implemented?",
        "expected_type": "code_search",
        "expected_sources": ["src/flask/cli.py"],
    },
]

_PATH_REF_RE = re.compile(r"\b[a-zA-Z0-9_./-]+\.(?:py|rst|md)\b")


def evaluate_rag_questions(
    repo_id: str = "pallets_flask",
    data_dir: Path = PROJECT_ROOT / "data",
    questions: List[Dict[str, Any]] = FLASK_EVAL_QUESTIONS,
) -> Dict[str, Any]:
    """
    Run evaluation questions through the RAG pipeline and check:
      1. Question classification accuracy
      2. Correct source citation rate
      3. Unsupported claim rate (any cited path in answer missing from retrieved evidence)
    """
    repo_path = data_dir / "repos" / repo_id
    if not (data_dir / repo_id / "risk.json").is_file():
        raise FileNotFoundError(f"Analyzed repo data not found for '{repo_id}'")

    correct_sources = 0
    correct_types = 0
    unsupported_claims = 0
    llm_used_count = 0
    details: List[Dict[str, Any]] = []

    for item in questions:
        res = answer_repo_question(
            repo_id=repo_id,
            repo_path=repo_path if repo_path.is_dir() else None,
            data_dir=data_dir,
            question=item["question"],
        )
        if res.get("llm_used"):
            llm_used_count += 1

        cited_files = [s["file"] for s in res.get("sources", [])]
        evidence_files = {ev["file"] for ev in res.get("evidence_used", [])}
        evidence_text_blob = "\n".join(ev.get("text", "") for ev in res.get("evidence_used", []))

        has_expected_source = any(
            any(exp in cf for cf in cited_files) for exp in item["expected_sources"]
        )
        if has_expected_source:
            correct_sources += 1

        type_ok = res.get("question_type") == item["expected_type"]
        if type_ok:
            correct_types += 1

        # Verify every file path mentioned in the answer is grounded in retrieved evidence
        mentioned_paths = _PATH_REF_RE.findall(res.get("answer", ""))
        ungrounded = [
            p
            for p in mentioned_paths
            if p not in evidence_files and p not in evidence_text_blob
        ]
        has_unsupported = len(ungrounded) > 0 or (
            "not enough evidence" in res.get("answer", "").lower() and len(evidence_files) == 0
        )
        if has_unsupported:
            unsupported_claims += 1

        details.append(
            {
                "id": item["id"],
                "question": item["question"],
                "expected_type": item["expected_type"],
                "actual_type": res.get("question_type"),
                "retrieval_mode": res.get("retrieval_mode"),
                "correct_source": has_expected_source,
                "unsupported_claim": has_unsupported,
                "ungrounded_refs": ungrounded,
                "cited_sources": cited_files[:4],
            }
        )

    total = len(questions)
    return {
        "repo_id": repo_id,
        "total_questions": total,
        "classification_accuracy": round(correct_types / total, 4) if total else 0.0,
        "correct_source_count": correct_sources,
        "correct_source_rate": round(correct_sources / total, 4) if total else 0.0,
        "unsupported_claim_count": unsupported_claims,
        "unsupported_claim_rate": round(unsupported_claims / total, 4) if total else 0.0,
        "llm_used_count": llm_used_count,
        "details": details,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate RAG assistant source grounding across 20 questions.")
    parser.add_argument("--repo", default="pallets_flask")
    parser.add_argument("--output", default="")
    args = parser.parse_args()

    report = evaluate_rag_questions(repo_id=args.repo)
    print(json.dumps({k: v for k, v in report.items() if k != "details"}, indent=2))
    if args.output:
        out_p = Path(args.output)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
