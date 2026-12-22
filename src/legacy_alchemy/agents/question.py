"""Question engine — dispatches a question to role agents and aggregates findings.

Entry points:
  ask(question, graph, state)
      → routes → runs selected agents → SpecWriter aggregates → Markdown answer

  ask_role(question, role_id, graph, state)
      → runs one specific role agent → returns its Finding
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from legacy_alchemy.agents.roles.base import Finding, partial_banner
from legacy_alchemy.agents.roles.registry import REGISTRY
from legacy_alchemy.agents.router import extract_topic, route
from legacy_alchemy.services.query import QueryService
from legacy_alchemy.store.progress import MigrationState


def ask(
    question: str,
    graph: QueryService,
    state: MigrationState,
    *,
    max_roles: int = 5,
    legacy_dir: Path | None = None,
) -> str:
    """Run the full multi-agent Q&A pipeline.

    Returns a Markdown string ready to display in Kiro chat.
    If `legacy_dir` is provided, writes the spec to specs/<topic>.md.
    """
    topic = extract_topic(question)
    role_ids = route(question, max_roles=max_roles)

    findings: list[Finding] = []
    errors: list[str] = []

    for role_id in role_ids:
        cls = REGISTRY.get(role_id)
        if cls is None:
            continue
        try:
            agent = cls(graph, state)
            finding = agent.run(question, topic)
            findings.append(finding)
        except Exception as exc:
            errors.append(f"{role_id}: {exc}")

    md = _render_answer(question, topic, findings, errors, state.partial_files())

    if legacy_dir is not None:
        _write_spec(md, topic, legacy_dir)

    return md


def ask_role(
    question: str,
    role_id: str,
    graph: QueryService,
    state: MigrationState,
) -> Finding | None:
    """Run a single role agent and return its Finding (also persisted to memory)."""
    cls = REGISTRY.get(role_id)
    if cls is None:
        return None
    topic = extract_topic(question)
    agent = cls(graph, state)
    return agent.run(question, topic)


def findings_for_topic(topic: str, state: MigrationState) -> list[dict[str, Any]]:
    """Retrieve all persisted agent findings for a topic from agent_memory."""
    safe = topic.lower().replace(" ", "_")[:40]
    all_mem = state.memory_all()
    results = []
    for key, value in all_mem.items():
        if isinstance(key, str) and key.endswith(f":{safe}"):
            if isinstance(value, dict):
                results.append(value)
    return results


def generate_spec(
    topic: str,
    state: MigrationState,
    legacy_dir: Path,
) -> str:
    """Re-render the spec from persisted agent_memory without re-running agents."""
    findings_dicts = findings_for_topic(topic, state)
    if not findings_dicts:
        return f"No findings for topic '{topic}'. Run `legacy-alchemy ask` first."

    findings = [
        Finding(
            role=d.get("role", ""),
            role_label=d.get("role_label", d.get("role", "")),
            topic=d.get("topic", topic),
            question=d.get("question", ""),
            files=d.get("files", []),
            concerns=d.get("concerns", []),
            recommendations=d.get("recommendations", []),
            metadata=d.get("metadata", {}),
        )
        for d in findings_dicts
    ]
    md = _render_answer(
        findings[0].question if findings else topic,
        topic,
        findings,
        [],
        state.partial_files(),
    )
    _write_spec(md, topic, legacy_dir)
    return md


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def _render_answer(
    question: str,
    topic: str,
    findings: list[Finding],
    errors: list[str],
    partial: Mapping[str, str] | None = None,
) -> str:
    now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    lines = [
        f"# Legacy Alchemy Analysis: {topic.title()}",
        "",
        f"> **Question:** {question}  ",
        f"> **Generated:** {now}  ",
        f"> **Agents:** {', '.join(f.role_label for f in findings)}",
        "",
        "---",
        "",
    ]
    lines += partial_banner(partial or {})

    for finding in findings:
        lines.append(finding.to_markdown_section(partial))
        lines.append("---")
        lines.append("")

    if errors:
        lines += ["## ⚠ Agent Errors", ""]
        for e in errors:
            lines.append(f"- {e}")
        lines.append("")

    # Aggregate unique recommendations across all agents
    all_recs: list[str] = []
    seen: set[str] = set()
    for f in findings:
        for r in f.recommendations:
            if r not in seen:
                all_recs.append(r)
                seen.add(r)

    if all_recs:
        lines += [
            "## Consolidated Recommendations",
            "",
        ]
        for i, rec in enumerate(all_recs[:15], 1):
            lines.append(f"{i}. {rec}")
        lines.append("")

    lines += [
        "---",
        "",
        "*Generated by Legacy Alchemy multi-agent pipeline. "
        "Treat findings as a starting point — validate with your team.*",
    ]

    return "\n".join(lines) + "\n"


def _write_spec(md: str, topic: str, legacy_dir: Path) -> Path:
    specs_dir = legacy_dir / "specs"
    specs_dir.mkdir(exist_ok=True)
    safe = re.sub(r"[^a-z0-9]+", "-", topic.lower()).strip("-")
    path = specs_dir / f"{safe}.md"
    path.write_text(md, encoding="utf-8", newline="\n")
    return path


import re  # noqa: E402  (placed here to avoid circular at module level)
