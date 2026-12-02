"""Database Administrator (DBA) role agent."""

from __future__ import annotations

from legacy_alchemy.agents.roles.base import Finding, RoleAgent


class DatabaseAdmin(RoleAgent):
    role = "database_admin"
    role_label = "Database Administrator"
    trigger_keywords = [
        "database",
        "dba",
        "sql",
        "query",
        "index",
        "schema",
        "table",
        "migration",
        "transaction",
        "deadlock",
        "performance",
        "backup",
        "replication",
        "sharding",
        "partition",
        "vacuum",
        "explain",
        "stored procedure",
        "trigger",
        "view",
        "constraint",
    ]
    description = (
        "Schema design, query performance, migration safety, index strategy, data "
        "integrity"
    )

    def analyse(self, question: str, topic: str) -> Finding:
        migration_rows = self._cypher(
            "MATCH (f:File) WHERE toLower(f.path) CONTAINS 'migrat' OR toLower(f.path) "
            "CONTAINS 'alembic' "
            "RETURN f.path AS path ORDER BY f.path"
        )
        migration_files = [r["path"] for r in migration_rows]

        db_files = (
            self._files_touching("database")
            + self._files_touching("connection")
            + self._files_touching("session")
            + self._files_touching("transaction")
        )
        query_files = (
            self._files_touching("query")
            + self._files_touching("repository")
            + self._files_touching("dao")
        )
        topic_files = self._files_touching(topic) if len(topic) > 3 else []

        concerns: list[str] = []
        if migration_files:
            concerns.append(
                f"{len(migration_files)} migration file(s) found — test all migrations "
                f"on a copy of production data"
            )
        if not migration_files:
            concerns.append(
                "No migration files found — schema changes may be applied manually"
            )
        if not query_files:
            concerns.append(
                "No query/repository layer found — SQL may be scattered across "
                "business logic files"
            )
        if db_files:
            concerns.append(
                f"{len(db_files)} database connection file(s) — verify connection "
                f"pooling strategy"
            )

        recommendations = [
            "Back up production data before running any migration",
            "Test all migrations on a full copy of production data, not just fixtures",
            "Add a centralised query layer (repository pattern) in the new codebase",
            "Review index strategy — missing indexes are the most common legacy "
            "performance issue",
            "Define a data retention policy before migration to avoid copying stale "
            "data",
            "Use `EXPLAIN ANALYZE` on critical queries in the legacy system before "
            "rewriting",
        ]

        return self._make_finding(
            question,
            topic,
            files=list(dict.fromkeys(topic_files + migration_files + db_files))[:20],
            concerns=concerns,
            recommendations=recommendations,
            metadata={
                "migration_files": len(migration_files),
                "db_files": len(db_files),
                "query_files": len(query_files),
            },
        )
