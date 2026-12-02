"""Backend Engineer role agent."""

from __future__ import annotations

from legacy_alchemy.agents.roles.base import Finding, RoleAgent


class BackendEngineer(RoleAgent):
    role = "backend_engineer"
    role_label = "Backend Engineer"
    trigger_keywords = [
        "api",
        "endpoint",
        "service",
        "database",
        "model",
        "schema",
        "query",
        "orm",
        "migration",
        "backend",
        "server",
        "controller",
        "repository",
        "dao",
        "data",
        "rest",
        "graphql",
        "grpc",
    ]
    description = "Data models, API surface, DB schemas, service layer, ORM patterns"

    def analyse(self, question: str, topic: str) -> Finding:
        # Data model files
        model_files = (
            self._files_touching("model")
            + self._files_touching("schema")
            + self._files_touching("entity")
            + self._files_touching("dao")
        )

        # API / controller files
        api_files = (
            self._files_touching("controller")
            + self._files_touching("router")
            + self._files_touching("endpoint")
            + self._files_touching("handler")
        )

        # Topic-specific files
        topic_files = self._files_touching(topic) if len(topic) > 3 else []

        # Hub files (most-imported = architectural core)
        hubs = [p for p, _ in self._graph.hub_files(top_n=5)]

        # Migration files
        migration_rows = self._cypher(
            "MATCH (f:File) WHERE toLower(f.path) CONTAINS 'migrat' RETURN f.path AS "
            "path"
        )
        migration_files = [r["path"] for r in migration_rows]

        all_files = list(dict.fromkeys(topic_files + model_files + api_files))

        concerns: list[str] = []
        if not model_files:
            concerns.append("No data model files detected — schema may be undocumented")
        if not api_files:
            concerns.append("No API surface files found — entry points unclear")
        if migration_files:
            concerns.append(
                f"{len(migration_files)} migration file(s) found — verify schema is up "
                f"to date"
            )
        for hub in hubs:
            if hub in all_files:
                concerns.append(
                    f"`{hub}` is a hub module (high fan-in) — changes here have wide "
                    f"impact"
                )

        recommendations = [
            "Define explicit API contracts (OpenAPI / protobuf) before rewriting",
            "Extract data access into a repository layer if not already present",
            "Run all DB migrations in a transaction with a rollback plan",
            "Pin ORM version and audit N+1 query patterns before migration",
        ]
        if model_files:
            recommendations.append(
                f"Prioritise rewriting {len(model_files)} model file(s) first — they "
                f"anchor the schema"
            )

        return self._make_finding(
            question,
            topic,
            files=all_files[:20],
            concerns=concerns,
            recommendations=recommendations,
            metadata={
                "model_files": len(model_files),
                "api_files": len(api_files),
                "migration_files": len(migration_files),
                "hub_files": hubs,
            },
        )
