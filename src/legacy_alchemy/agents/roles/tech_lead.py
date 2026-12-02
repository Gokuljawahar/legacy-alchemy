"""Tech Lead role agent — cross-cutting view across all concerns."""

from __future__ import annotations

from legacy_alchemy.agents.roles.base import Finding, RoleAgent


class TechLead(RoleAgent):
    role = "tech_lead"
    role_label = "Tech Lead"
    trigger_keywords = [
        "modernise",
        "migrate",
        "rewrite",
        "refactor",
        "strategy",
        "approach",
        "plan",
        "roadmap",
        "priority",
        "risk",
        "effort",
        "timeline",
        "team",
        "tech debt",
        "legacy",
        "overview",
        "summary",
        "where do i start",
        "how to",
        "what should",
    ]
    description = (
        "Modernisation roadmap, risk/effort matrix, migration strategy, team guidance"
    )

    def analyse(self, question: str, topic: str) -> Finding:
        stats = self._graph.stats()
        hubs = self._graph.hub_files(top_n=5)
        comps = self._graph.connected_components()

        # Size risk signal
        total_lines = stats.get("total_lines", 0)
        file_count = stats.get("files", 0)
        edge_count = stats.get("dependencies", 0)

        # Test coverage proxy
        test_rows = self._cypher(
            "MATCH (f:File) WHERE toLower(f.path) CONTAINS 'test' RETURN count(f) AS n"
        )
        test_count = test_rows[0]["n"] if test_rows else 0
        test_ratio = round(test_count / max(file_count, 1) * 100)

        topic_files = self._files_touching(topic) if len(topic) > 3 else []

        concerns: list[str] = []
        if total_lines > 50_000:
            concerns.append(
                f"Large codebase ({total_lines:,} lines) — consider strangler-fig "
                f"pattern, not big-bang rewrite"
            )
        if edge_count > file_count * 3:
            concerns.append(
                "High coupling (avg fan-out > 3) — decomposition will be difficult "
                "without interfaces first"
            )
        if test_ratio < 20:
            concerns.append(
                f"Low test-to-code ratio ({test_ratio}%) — migration risk is HIGH "
                f"without coverage improvement"
            )
        if len(comps) == 1 and file_count > 10:
            concerns.append(
                "Monolithic dependency structure — plan service boundaries before "
                "writing code"
            )
        if hubs:
            concerns.append(
                f"Top hub: `{hubs[0][0]}` imported by {hubs[0][1]} files — migrate "
                f"this last"
            )

        # Risk/effort signals
        complexity = (
            "high"
            if total_lines > 50_000
            else ("medium" if total_lines > 10_000 else "low")
        )

        recommendations = [
            "Start with the strangler-fig pattern — wrap legacy endpoints and migrate "
            "incrementally",
            f"Phase 1: Write characterisation tests on the {len(hubs)} hub modules",
            "Phase 2: Extract and stabilise shared utilities into an internal library",
            "Phase 3: Migrate leaf modules (low fan-in) first to build confidence",
            f"Phase 4: Migrate hub modules last — `{hubs[0][0] if hubs else '<hub>'}` "
            f"is highest risk",
            "Run legacy and new systems in parallel until 100% traffic is migrated",
            "Define a 'done' checklist: tests, docs, monitoring, runbook, rollback "
            "plan",
        ]

        return self._make_finding(
            question,
            topic,
            files=topic_files[:10],
            concerns=concerns,
            recommendations=recommendations,
            metadata={
                "total_files": file_count,
                "total_lines": total_lines,
                "total_edges": edge_count,
                "components": len(comps),
                "test_ratio_pct": test_ratio,
                "complexity": complexity,
                "top_hub": hubs[0][0] if hubs else None,
            },
        )
