"""Documentation Writer role agent."""

from __future__ import annotations

from legacy_alchemy.agents.roles.base import Finding, RoleAgent


class DocumentationWriter(RoleAgent):
    role = "documentation_writer"
    role_label = "Documentation Writer"
    trigger_keywords = [
        "documentation",
        "doc",
        "readme",
        "guide",
        "tutorial",
        "explain",
        "describe",
        "comment",
        "docstring",
        "wiki",
        "knowledge",
        "onboard",
        "understand",
        "what does",
        "how does",
        "why",
    ]
    description = (
        "Documentation gaps, docstring coverage, README quality, onboarding friction"
    )

    def analyse(self, question: str, topic: str) -> Finding:
        stats = self._graph.stats()
        total = stats.get("files", 0)

        # Files with no docstring (Python: symbols without documentation)
        # Heuristic: large files with no summary in state
        undoc_rows = self._cypher(
            "MATCH (f:File) WHERE f.lines > 50 RETURN f.path AS path, f.lines AS lines "
            "ORDER BY lines DESC"
        )
        large_files = [r["path"] for r in undoc_rows]

        # Find README/doc files
        doc_rows = self._cypher(
            "MATCH (f:File) WHERE toLower(f.path) =~ "
            "'.*(readme|changelog|contributing|license|doc).*' "
            "RETURN f.path AS path"
        )
        doc_files = [r["path"] for r in doc_rows]

        topic_files = self._summaries_matching(topic)[:10]

        # Modules with empty summaries (undocumented)
        undocumented = []
        for path in large_files[:30]:
            mod = self._state.modules.get(path)
            if mod and (not mod.summary or "none detected" in mod.summary.lower()):
                undocumented.append(path)

        concerns: list[str] = []
        if not doc_files:
            concerns.append(
                "No README or documentation files found in the scanned source"
            )
        if undocumented:
            concerns.append(
                f"{len(undocumented)} large file(s) have no meaningful documentation"
            )
        if total > 20 and len(doc_files) < 2:
            concerns.append(
                "Large codebase with minimal docs — onboarding time will be high"
            )

        recommendations = [
            "Generate a module index from the LAS specs as a starting README",
            "Add docstrings to all public functions before migration (improves LLM "
            "accuracy later)",
            "Write an Architecture Decision Record (ADR) for each major design choice",
            "Create an onboarding guide covering local setup, key concepts, and "
            "gotchas",
            "Document all non-obvious business rules as inline comments",
        ]

        return self._make_finding(
            question,
            topic,
            files=list(dict.fromkeys(topic_files + doc_files))[:20],
            concerns=concerns,
            recommendations=recommendations,
            metadata={
                "doc_files": len(doc_files),
                "undocumented": len(undocumented),
                "total_files": total,
            },
        )
