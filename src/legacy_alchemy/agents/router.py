"""Question Router — maps a natural-language question to a set of role agents.

Strategy: keyword scoring + always include TechLead for overview questions.
Each role declares `trigger_keywords`. The router scores the question against
every role and selects the top-N matches.

When an LLM backend is available, replace `route()` with an LLM classifier
that returns a JSON list of role IDs. The rest of the system is unchanged.
"""

from __future__ import annotations

import re

from legacy_alchemy.agents.roles.registry import REGISTRY, all_roles

# Roles that are always included regardless of the question
_ALWAYS_INCLUDE: set[str] = {"tech_lead"}

# Maximum roles to dispatch per question (keeps output focused)
_MAX_ROLES = 5


def _normalise(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]", " ", text.lower())


def _score(question_norm: str, keywords: list[str]) -> float:
    score = 0.0
    for kw in keywords:
        kw_norm = _normalise(kw)
        # Exact phrase match scores higher than partial
        if kw_norm in question_norm:
            score += 2.0 if len(kw_norm.split()) > 1 else 1.0
    return score


def route(question: str, max_roles: int = _MAX_ROLES) -> list[str]:
    """Return a list of role IDs most relevant to *question*.

    Always includes TechLead. Remaining slots filled by keyword score.
    Returns role IDs (strings), not class instances.
    """
    q_norm = _normalise(question)
    scores: list[tuple[str, float]] = []

    for role_cls in all_roles():
        role_id = role_cls.role
        if role_id in _ALWAYS_INCLUDE:
            continue
        score = _score(q_norm, role_cls.trigger_keywords)
        if score > 0:
            scores.append((role_id, score))

    # Sort by score descending
    scores.sort(key=lambda x: x[1], reverse=True)

    # Pick top (max_roles - len(ALWAYS_INCLUDE)) scored roles
    slots = max_roles - len(_ALWAYS_INCLUDE)
    selected = [role_id for role_id, _ in scores[:slots]]

    # Always prepend fixed roles
    result = list(_ALWAYS_INCLUDE) + selected

    # If nothing scored, add backend + architect as sensible defaults
    if len(result) == len(_ALWAYS_INCLUDE):
        result += ["solution_architect", "backend_engineer"]

    return result


def extract_topic(question: str) -> str:
    """Extract a short topic label from the question (used as memory key prefix).

    Removes common question words and returns the most informative fragment.
    """
    stop = {
        "how",
        "do",
        "i",
        "should",
        "we",
        "what",
        "is",
        "are",
        "the",
        "a",
        "an",
        "to",
        "for",
        "in",
        "of",
        "my",
        "our",
        "this",
        "that",
        "can",
        "could",
        "would",
        "please",
        "help",
        "me",
        "modernise",
        "modernize",
        "migrate",
        "rewrite",
        "refactor",
        "explain",
        "describe",
        "tell",
        "about",
        "with",
        "and",
        "or",
        "if",
        "when",
    }
    words = re.sub(r"[^a-z0-9 ]", " ", question.lower()).split()
    meaningful = [w for w in words if w not in stop and len(w) > 2]
    topic = " ".join(meaningful[:4])
    return topic or question[:40].lower()


def describe_routing(question: str) -> str:
    """Human-readable string explaining the routing decision."""
    roles = route(question)
    topic = extract_topic(question)
    role_labels = []
    for rid in roles:
        cls = REGISTRY.get(rid)
        role_labels.append(cls.role_label if cls else rid)
    return f"Topic: '{topic}'\nAgents: {', '.join(role_labels)}"
