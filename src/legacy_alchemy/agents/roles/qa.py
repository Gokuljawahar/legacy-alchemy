"""QA Engineer role agent."""

from __future__ import annotations

from legacy_alchemy.agents.roles.base import Finding, RoleAgent


class QAEngineer(RoleAgent):
    role = "qa_engineer"
    role_label = "QA Engineer"
    trigger_keywords = [
        "test",
        "qa",
        "quality",
        "coverage",
        "bug",
        "regression",
        "unit",
        "integration",
        "e2e",
        "fixture",
        "mock",
        "stub",
        "assert",
        "spec",
        "behaviour",
        "contract",
        "edge case",
    ]
    description = "Test coverage gaps, edge cases, missing contracts, regression risk"

    def analyse(self, question: str, topic: str) -> Finding:
        # Find test files
        test_rows = self._cypher(
            "MATCH (f:File) WHERE toLower(f.path) CONTAINS 'test' OR toLower(f.path) "
            "CONTAINS 'spec' "
            "RETURN f.path AS path, f.lines AS lines ORDER BY f.lines DESC"
        )
        test_files = [r["path"] for r in test_rows]

        # Find production files with no test file importing them
        untested_rows = self._cypher(
            """
            MATCH (f:File)
            WHERE NOT toLower(f.path) CONTAINS 'test'
              AND NOT toLower(f.path) CONTAINS 'spec'
              AND NOT EXISTS {
                MATCH (t:File)-[:IMPORTS]->(f)
                WHERE toLower(t.path) CONTAINS 'test'
              }
            RETURN f.path AS path, f.language AS lang
            ORDER BY f.path
            """
        )
        untested_files = [r["path"] for r in untested_rows]

        topic_files = self._files_touching(topic) if len(topic) > 3 else []
        mock_files = (
            self._files_touching("mock")
            + self._files_touching("stub")
            + self._files_touching("fixture")
        )

        concerns: list[str] = []
        if untested_files:
            concerns.append(
                f"{len(untested_files)} production file(s) have no test file importing "
                f"them"
            )
        if not test_files:
            concerns.append(
                "No test files found — the codebase has zero automated test coverage"
            )
        if not mock_files:
            concerns.append(
                "No mock/stub files found — external dependencies may not be isolated "
                "in tests"
            )
        for f in topic_files:
            if f in untested_files:
                concerns.append(
                    f"`{f}` is relevant to this topic but has no test coverage"
                )

        recommendations = [
            "Write characterisation tests (golden-master) on the legacy code before "
            "rewriting",
            "Identify all external dependencies and add test doubles before migration",
            "Prioritise contract tests on the API surface — they survive rewrites",
            "Add mutation testing after achieving basic coverage to find weak "
            "assertions",
            "Track coverage per module in CI to prevent regression during migration",
        ]
        if untested_files:
            recommendations.append(
                f"Highest risk: {untested_files[0]} — add tests here first"
            )

        return self._make_finding(
            question,
            topic,
            files=list(dict.fromkeys(topic_files + test_files[:10]))[:20],
            concerns=concerns,
            recommendations=recommendations,
            metadata={
                "test_files": len(test_files),
                "untested_files": len(untested_files),
                "mock_files": len(mock_files),
                "untested_list": untested_files[:10],
            },
        )
