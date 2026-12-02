"""Solution Architect role agent."""

from __future__ import annotations

from typing import Any

from legacy_alchemy.agents.roles.base import Finding, RoleAgent


class SolutionArchitect(RoleAgent):
    role = "solution_architect"
    role_label = "Solution Architect"
    trigger_keywords = [
        "architecture",
        "design",
        "system",
        "module",
        "boundary",
        "layer",
        "coupling",
        "cohesion",
        "dependency",
        "pattern",
        "structure",
        "microservice",
        "monolith",
        "decompose",
        "refactor",
        "interface",
        "contract",
        "integration",
        "component",
        "service",
        "domain",
    ]
    description = (
        "System boundaries, coupling analysis, decomposition strategy, integration "
        "points"
    )

    def analyse(self, question: str, topic: str) -> Finding:
        # Hub files = highest fan-in = most critical coupling points
        hub_tuples = self._graph.hub_files(top_n=10)
        hubs = [(p, n) for p, n in hub_tuples if n > 0]

        # Isolated files (leaf nodes with no imports and not imported)
        isolated_rows = self._cypher(
            """
            MATCH (f:File)
            WHERE NOT (f)-[:IMPORTS]->() AND NOT ()-[:IMPORTS]->(f)
            RETURN f.path AS path
            """
        )
        isolated = [r["path"] for r in isolated_rows]

        topic_files = self._files_touching(topic) if len(topic) > 3 else []
        components = self._graph.connected_components()
        stats = self._graph.stats()

        # Import chain for the most central hub
        chain_info: dict[str, Any] = {}
        if hubs and topic_files:
            chain = self._graph.import_chain(topic_files[0], hubs[0][0])
            if chain:
                chain_info = {"from": topic_files[0], "to": hubs[0][0], "chain": chain}

        concerns: list[str] = []
        for path, fan_in in hubs[:3]:
            concerns.append(
                f"`{path}` has fan-in={fan_in} — a change here breaks {fan_in} "
                f"consumers"
            )
        if len(components) == 1 and stats["files"] > 10:
            concerns.append(
                "All files are in one strongly-connected component — high coupling, "
                "hard to decompose"
            )
        if isolated:
            concerns.append(
                f"{len(isolated)} isolated file(s) — potential dead code or entry "
                f"points"
            )
        if stats["dependencies"] == 0:
            concerns.append(
                "No import edges detected — either a polyglot codebase or import "
                "resolution failed"
            )

        recommendations = [
            "Draw the dependency graph before designing the target architecture",
            "Start decomposition from hub files — define stable interfaces for them "
            "first",
            "Identify bounded contexts using the connected-components view",
            "Enforce layering (data → service → controller) with linting rules in the "
            "new codebase",
            "Move isolated files last — verify they're not hidden entry points (e.g. "
            "cron scripts)",
        ]

        return self._make_finding(
            question,
            topic,
            files=list(dict.fromkeys(topic_files + [p for p, _ in hubs]))[:20],
            concerns=concerns,
            recommendations=recommendations,
            metadata={
                "total_files": stats["files"],
                "total_edges": stats["dependencies"],
                "components": stats["components"],
                "top_hubs": [(p, n) for p, n in hubs[:5]],
                "isolated_count": len(isolated),
                "import_chain": chain_info,
            },
        )
