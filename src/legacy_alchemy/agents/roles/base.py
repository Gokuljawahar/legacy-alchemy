"""Base class for all Legacy Alchemy role agents.

Each role agent:
  1. Receives a question and a topic derived from it.
  2. Queries the relate graph (read-only Cypher) for its area of concern.
  3. Reads relevant module summaries and business rules from state.db.
  4. Returns a Finding — a structured dict that gets written to agent_memory.
  5. Produces a Markdown section that the SpecWriter assembles into the final spec.

To add an LLM backend, override `analyse()` and replace the heuristic
implementation with an LLM call that receives `self._build_context()` as
the prompt payload.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from legacy_alchemy.services.query import QueryService
from legacy_alchemy.store.progress import MigrationState


def partial_note(reason: str) -> str:
    """The note shown next to a file that did not parse (T17 keeps this wording)."""
    return f"(partial: {reason}, symbols may be missing)"


def partial_banner(partial: Mapping[str, str]) -> list[str]:
    """Markdown lines warning that some files did not parse; empty if none."""
    if not partial:
        return []
    lines = [
        f"> ⚠ **Partial files:** {len(partial)} file(s) did not parse, so their "
        "symbols are unknown, not absent. This answer may be incomplete.",
    ]
    lines += [
        f"> - `{path}` {partial_note(why)}" for path, why in sorted(partial.items())
    ]
    lines.append("")
    return lines


@dataclass
class Finding:
    """Structured output produced by a role agent for one question/topic."""

    role: str  # e.g. "backend_engineer"
    role_label: str  # e.g. "Backend Engineer"
    topic: str  # derived from the user's question
    question: str  # original question verbatim
    files: list[str] = field(default_factory=list)  # relevant files
    concerns: list[str] = field(default_factory=list)  # issues found
    recommendations: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return {
            "role": self.role,
            "role_label": self.role_label,
            "topic": self.topic,
            "question": self.question,
            "files": self.files,
            "concerns": self.concerns,
            "recommendations": self.recommendations,
            "metadata": self.metadata,
            "created_at": self.created_at,
        }

    def memory_key(self) -> str:
        """Key used in state.db agent_memory table."""
        safe_topic = self.topic.lower().replace(" ", "_").replace("/", "_")[:40]
        return f"{self.role}:{safe_topic}"

    def to_markdown_section(self, partial: Mapping[str, str] | None = None) -> str:
        """Render this finding as a Markdown section for the topic spec.

        `partial` maps files that did not parse to a short reason. Such a file is
        listed with that note, because its symbols are unknown, not absent.
        """
        partial = partial or {}
        lines = [
            f"## {self.role_label}",
            "",
        ]
        if self.files:
            lines += ["**Relevant files**", ""]
            for f in self.files[:15]:
                note = f" {partial_note(partial[f])}" if f in partial else ""
                lines.append(f"- `{f}`{note}")
            lines.append("")

        if self.concerns:
            lines += ["**Concerns / findings**", ""]
            for c in self.concerns:
                lines.append(f"- {c}")
            lines.append("")

        if self.recommendations:
            lines += ["**Recommendations**", ""]
            for r in self.recommendations:
                lines.append(f"- {r}")
            lines.append("")

        if self.metadata:
            lines += ["**Additional context**", ""]
            for k, v in self.metadata.items():
                lines.append(f"- **{k}**: {v}")
            lines.append("")

        return "\n".join(lines)


class RoleAgent(ABC):
    """Abstract base for all role agents."""

    #: Short snake_case identifier — used as the memory key prefix
    role: str = ""
    #: Human-readable label shown in specs and status output
    role_label: str = ""
    #: Keywords that make the router select this agent
    trigger_keywords: list[str] = []
    #: Brief description shown in `legacy-alchemy ask --list`
    description: str = ""

    def __init__(self, graph: QueryService, state: MigrationState) -> None:
        self._graph = graph
        self._state = state

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------

    def run(self, question: str, topic: str) -> Finding:
        """Analyse the question from this role's perspective.

        Returns a Finding and persists it to agent_memory.
        """
        finding = self.analyse(question, topic)
        # Persist to agent_memory so the SpecWriter can aggregate later
        self._state.memory_set(
            finding.memory_key(),
            finding.to_dict(),
            agent=self.role,
        )
        return finding

    # ------------------------------------------------------------------
    # To override with LLM: replace analyse() body with an LLM call
    # that receives self._build_context(question, topic) as the prompt.
    # ------------------------------------------------------------------

    @abstractmethod
    def analyse(self, question: str, topic: str) -> Finding:
        """Heuristic implementation — override with LLM call when ready."""

    # ------------------------------------------------------------------
    # Shared graph helpers available to all role agents
    # ------------------------------------------------------------------

    def _files_touching(self, keyword: str) -> list[str]:
        return [r["path"] for r in self._graph.files_touching(keyword)]

    def _cypher(
        self, stmt: str, params: dict[str, Any] | None = None
    ) -> list[dict[str, Any]]:
        try:
            return self._graph.cypher(stmt, params or {})
        except Exception:
            return []

    def _summaries_matching(self, query: str) -> list[str]:
        return [r["relative_path"] for r in self._state.search_summaries(query)]

    def _business_rules_for(self, path: str) -> list[str]:
        mod = self._state.modules.get(path)
        return mod.business_rules if mod else []

    def _build_context(self, question: str, topic: str) -> dict[str, Any]:
        """Structured context payload — pass to an LLM as the prompt body."""
        return {
            "role": self.role_label,
            "question": question,
            "topic": topic,
            "graph_stats": self._graph.stats(),
        }

    def _make_finding(
        self,
        question: str,
        topic: str,
        files: list[str],
        concerns: list[str],
        recommendations: list[str],
        metadata: dict[str, Any] | None = None,
    ) -> Finding:
        return Finding(
            role=self.role,
            role_label=self.role_label,
            topic=topic,
            question=question,
            files=list(dict.fromkeys(files)),  # dedup, preserve order
            concerns=concerns,
            recommendations=recommendations,
            metadata=metadata or {},
        )
