import re
from typing import Literal

QuestionCategory = Literal[
    "impact",
    "dependency",
    "risk",
    "metrics",
    "git_history",
    "code_search",
]


def classify_question(question: str) -> QuestionCategory:
    """
    Classify a repository question into one of:
      - impact: blast radius / what depends on / what breaks if X changes
      - dependency: imports / imported by / circular dependencies / graph
      - risk: why is X risky / highest risk / ML risk
      - metrics: complexity / LOC / functions / classes / code quality / smells
      - git_history: commits / churn / bug fixes / contributors / recent changes
      - code_search: semantic code/documentation search
    """
    q = question.lower().strip()

    if any(
        kw in q
        for kw in (
            "what depends on",
            "depends on",
            "dependents of",
            "impact of",
            "blast radius",
            "if i change",
            "what breaks",
            "affected by",
            "change impact",
        )
    ):
        return "impact"

    if any(
        kw in q
        for kw in (
            "circular depend",
            "import cycle",
            "who imports",
            "what imports",
            "does it import",
            "dependencies of",
            "imports of",
            "pagerank",
            "in_degree",
            "out_degree",
            "coupling",
        )
    ):
        return "dependency"

    if any(
        kw in q
        for kw in (
            "risky",
            "highest risk",
            "top risk",
            "risk score",
            "risk factor",
            "riskiest",
            "ml risk",
            "bug probability",
            "predict",
        )
    ):
        return "risk"

    if any(
        kw in q
        for kw in (
            "highest complexity",
            "most complex",
            "cyclomatic",
            "cc_max",
            "cc_avg",
            "largest file",
            "most lines",
            "loc",
            "how many files",
            "how many functions",
            "code quality",
            "technical debt",
            "code smell",
            "smells",
        )
    ):
        return "metrics"

    if any(
        kw in q
        for kw in (
            "churn",
            "most commits",
            "commit count",
            "bug fix",
            "bug-fix",
            "buggy",
            "contributors",
            "authors",
            "git history",
            "last 90 days",
            "most changed",
        )
    ):
        return "git_history"

    # Generic "import" / "dependency" check if not matched as semantic
    if re.search(r"\b(imports?|imported by)\b", q):
        return "dependency"

    return "code_search"
