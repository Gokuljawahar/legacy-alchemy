"""API Designer role agent."""

from __future__ import annotations

from legacy_alchemy.agents.roles.base import Finding, RoleAgent


class APIDesigner(RoleAgent):
    role = "api_designer"
    role_label = "API Designer"
    trigger_keywords = [
        "api",
        "rest",
        "graphql",
        "grpc",
        "openapi",
        "swagger",
        "contract",
        "endpoint",
        "route",
        "versioning",
        "pagination",
        "rate limit",
        "request",
        "response",
        "payload",
        "schema",
        "interface",
        "consumer",
    ]
    description = (
        "API contract extraction, versioning strategy, breaking-change analysis"
    )

    def analyse(self, question: str, topic: str) -> Finding:
        route_files = (
            self._files_touching("route")
            + self._files_touching("router")
            + self._files_touching("endpoint")
            + self._files_touching("url")
        )
        _view_files = self._files_touching("view") + self._files_touching("controller")
        topic_files = self._files_touching(topic) if len(topic) > 3 else []

        # Find REST verb symbols
        verb_rows = self._cypher(
            "MATCH (f:File)-[:DEFINES]->(s:Symbol) "
            "WHERE toLower(s.name) =~ "
            "'^(get|post|put|patch|delete|list|create|update|remove).*' "
            "RETURN f.path AS path, s.name AS sym ORDER BY f.path LIMIT 40"
        )
        endpoint_symbols = [(r["path"], r["sym"]) for r in verb_rows]
        endpoint_files = list({r[0] for r in endpoint_symbols})

        concerns: list[str] = []
        if not (route_files or endpoint_files):
            concerns.append(
                "No API surface detected — service may have no HTTP interface or "
                "routes are undocumented"
            )
        if endpoint_symbols:
            concerns.append(
                f"{len(endpoint_symbols)} inferred endpoint symbol(s) — verify against "
                f"actual routes"
            )
        if not any("version" in f.lower() for f in route_files + endpoint_files):
            concerns.append(
                "No API versioning detected — breaking changes will affect all "
                "consumers immediately"
            )

        recommendations = [
            "Generate an OpenAPI spec from the inferred endpoints before rewriting",
            "Introduce API versioning (URL prefix /v1/ or header) from the first "
            "endpoint",
            "Define backward-compatibility rules before migration — agree with "
            "consumers first",
            "Add consumer-driven contract tests (Pact) to prevent breaking changes",
            "Document pagination, error response format, and rate limits in the "
            "OpenAPI spec",
        ]

        return self._make_finding(
            question,
            topic,
            files=list(dict.fromkeys(topic_files + route_files + endpoint_files))[:20],
            concerns=concerns,
            recommendations=recommendations,
            metadata={
                "route_files": len(route_files),
                "endpoint_files": len(endpoint_files),
                "inferred_endpoints": len(endpoint_symbols),
                "sample_endpoints": [s for _, s in endpoint_symbols[:8]],
            },
        )
