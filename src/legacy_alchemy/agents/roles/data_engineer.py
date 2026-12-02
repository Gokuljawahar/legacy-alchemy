"""Data Engineer role agent."""

from __future__ import annotations

from legacy_alchemy.agents.roles.base import Finding, RoleAgent


class DataEngineer(RoleAgent):
    role = "data_engineer"
    role_label = "Data Engineer"
    trigger_keywords = [
        "data",
        "pipeline",
        "etl",
        "elt",
        "warehouse",
        "lake",
        "kafka",
        "spark",
        "airflow",
        "dbt",
        "batch",
        "stream",
        "ingest",
        "transform",
        "export",
        "import",
        "csv",
        "parquet",
        "schema",
        "migration",
        "queue",
        "event",
        "message",
        "pubsub",
    ]
    description = "Data pipelines, ETL/ELT flows, schema evolution, event streaming"

    def analyse(self, question: str, topic: str) -> Finding:
        pipeline_files = (
            self._files_touching("pipeline")
            + self._files_touching("etl")
            + self._files_touching("ingest")
            + self._files_touching("transform")
        )
        queue_files = (
            self._files_touching("queue")
            + self._files_touching("kafka")
            + self._files_touching("rabbitmq")
            + self._files_touching("pubsub")
            + self._files_touching("celery")
        )
        export_files = (
            self._files_touching("export")
            + self._files_touching("csv")
            + self._files_touching("parquet")
            + self._files_touching("excel")
        )
        topic_files = self._files_touching(topic) if len(topic) > 3 else []

        # Find batch/scheduled jobs
        job_rows = self._cypher(
            "MATCH (f:File)-[:DEFINES]->(s:Symbol) "
            "WHERE toLower(s.name) =~ '.*(job|task|worker|batch|cron|schedule).*' "
            "RETURN f.path AS path, s.name AS sym ORDER BY f.path"
        )
        job_files = list({r["path"] for r in job_rows})

        concerns: list[str] = []
        if not pipeline_files and not queue_files:
            concerns.append(
                "No data pipeline or message queue code found — data flow may be "
                "synchronous and fragile"
            )
        if export_files:
            concerns.append(
                f"{len(export_files)} data export file(s) — ensure schema contract is "
                f"preserved in migration"
            )
        if job_files:
            concerns.append(
                f"{len(job_files)} batch/scheduled job file(s) — coordinate migration "
                f"with data team"
            )
        if queue_files:
            concerns.append(
                f"{len(queue_files)} queue/event file(s) — message schema changes "
                f"require consumer coordination"
            )

        recommendations = [
            "Catalogue all data sources and sinks before migration (data lineage)",
            "Version message schemas (Avro, Protobuf) to allow incremental migration",
            "Run the legacy and new pipeline in parallel during cutover — verify row "
            "counts match",
            "Add data quality checks (Great Expectations, dbt tests) in the new "
            "pipeline",
            "Define retention and partitioning strategy for the modernised store",
        ]

        return self._make_finding(
            question,
            topic,
            files=list(dict.fromkeys(topic_files + pipeline_files + queue_files))[:20],
            concerns=concerns,
            recommendations=recommendations,
            metadata={
                "pipeline_files": len(pipeline_files),
                "queue_files": len(queue_files),
                "export_files": len(export_files),
                "job_files": len(job_files),
            },
        )
