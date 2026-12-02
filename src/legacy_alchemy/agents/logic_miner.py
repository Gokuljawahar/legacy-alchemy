"""The Logic Miner agent.

Infers business rules and invariants from each ANALYZED module by
applying heuristic pattern recognition to the module's symbol names,
imports, and structural summary.

Findings are stored in persistent agentic memory inside the module's
state entry so the SpecWriter can reason across all modules without
re-reading source files.

Design note:
  Heuristic rules are intentionally explicit and readable so a future
  LLM-backed version can compare its own inferences against the
  deterministic baseline.  Replace `_mine_rules()` with an LLM call
  that receives the structural summary as context.
"""

from __future__ import annotations

import re
from typing import Any

from legacy_alchemy.graph import CodeGraph
from legacy_alchemy.state import MigrationState, ModuleStatus

# ---------------------------------------------------------------------------
# Pattern library  —  (regex_on_symbol_or_path, inferred_rule_template)
# ---------------------------------------------------------------------------
_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(r"auth|login|logout|password|token|jwt|session", re.I),
        "Authentication / authorisation concern detected",
    ),
    (
        re.compile(r"payment|checkout|invoice|billing|price|cart|order", re.I),
        "Financial / payment processing logic present",
    ),
    (
        re.compile(r"email|smtp|notification|send_mail|mailer", re.I),
        "Outbound notification / email sending",
    ),
    (
        re.compile(r"upload|download|s3|blob|storage|file", re.I),
        "File / object storage interaction",
    ),
    (re.compile(r"cache|redis|memcache|ttl", re.I), "Caching layer usage"),
    (
        re.compile(r"queue|rabbitmq|kafka|celery|worker|task|job", re.I),
        "Async task / message queue integration",
    ),
    (
        re.compile(r"report|export|csv|pdf|excel|xlsx", re.I),
        "Reporting / data export capability",
    ),
    (
        re.compile(r"search|elastic|solr|index|query", re.I),
        "Search / indexing functionality",
    ),
    (
        re.compile(r"validate|validator|schema|sanitize|constraint", re.I),
        "Input validation / data integrity enforcement",
    ),
    (
        re.compile(r"migrate|migration|seed|fixture|init_db", re.I),
        "Database migration / seeding logic",
    ),
    (re.compile(r"log|logger|audit|trace|event", re.I), "Logging / audit trail"),
    (re.compile(r"rate.?limit|throttle|quota", re.I), "Rate limiting / throttling"),
    (
        re.compile(r"encrypt|decrypt|hash|hmac|sign|verify", re.I),
        "Cryptographic operation",
    ),
    (
        re.compile(r"schedule|cron|timer|interval|periodic", re.I),
        "Scheduled / periodic task",
    ),
    (
        re.compile(r"webhook|callback|event.?handler|listener", re.I),
        "Event-driven / webhook handling",
    ),
    (
        re.compile(r"test|spec|mock|stub|fixture", re.I),
        "Test / quality-assurance code — not a production concern",
    ),
]


def _mine_rules(file_meta: dict[str, Any], summary: str) -> list[str]:
    """Return a deduplicated list of inferred business rules."""
    # Text corpus: symbol names + relative path + summary
    corpus = " ".join(
        [
            file_meta.get("relative_path", ""),
            " ".join(file_meta.get("symbols", [])),
            " ".join(file_meta.get("imports", [])),
            summary,
        ]
    )

    rules: list[str] = []
    seen: set[str] = set()
    for pattern, rule in _PATTERNS:
        if pattern.search(corpus) and rule not in seen:
            rules.append(rule)
            seen.add(rule)

    # Fallback: at least note what the module appears to do based on tier
    if not rules:
        tier_match = re.search(r"Tier\s*:\s*(\w+)", summary)
        if tier_match:
            tier = tier_match.group(1)
            rules.append(
                f"Module classified as [{tier.upper()}] — no specific business rules "
                f"inferred"
            )

    return rules


def run(graph: CodeGraph, state: MigrationState) -> int:
    """Mine business rules for all ANALYZED modules.

    Returns the number of modules processed.
    """
    analyzed = state.modules_by_status(ModuleStatus.ANALYZED)
    processed = 0

    for mod in analyzed:
        file_meta = next(
            (f for f in graph.all_files() if f["relative_path"] == mod.relative_path),
            {"relative_path": mod.relative_path, "symbols": [], "imports": []},
        )
        rules = _mine_rules(file_meta, mod.summary)
        state.set_module_status(
            mod.relative_path,
            ModuleStatus.ANALYZED,  # stays ANALYZED; SpecWriter will advance it
            business_rules=rules,
        )
        processed += 1

    return processed
