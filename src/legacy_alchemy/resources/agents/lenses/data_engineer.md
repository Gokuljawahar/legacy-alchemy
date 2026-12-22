+++
id = "data_engineer"
label = "Data Engineer"
description = "Data pipelines, ETL/ELT flows, schema evolution, event streaming"
order = 9
keywords = ["data", "pipeline", "etl", "elt", "warehouse", "lake", "kafka", "spark", "airflow", "dbt", "batch", "stream", "ingest", "transform", "export", "import", "csv", "parquet", "schema", "migration", "queue", "event", "message", "pubsub"]

[[facts]]
name = "pipelines"
label = "Pipeline files"
terms = ["pipeline", "etl", "ingest", "transform"]
relevant = true

[[facts]]
name = "queues"
label = "Queue and event files"
terms = ["queue", "kafka", "rabbitmq", "pubsub", "celery"]
relevant = true

[[facts]]
name = "exports"
label = "Data export files"
terms = ["export", "csv", "parquet", "excel"]

[[facts]]
name = "jobs"
label = "Files defining batch or scheduled jobs"
symbol = "(job|task|worker|batch|cron|schedule)"
+++

# Data Engineer lens

A checklist for an Analyst, Reviewer or Architect. `legacy-alchemy ask`
computes the facts listed above the line and prints them with this
checklist; it calls no model.

## Checks

- If there are no pipeline files and no queue files, the data flow may be synchronous and fragile
- If there are data export files, keep their schema contract in the migration
- If there are batch or scheduled job files, coordinate their migration with the data team
- If there are queue or event files, message schema changes need the consumers' agreement

## Recommendations

- Catalogue all data sources and sinks before migration (data lineage)
- Version message schemas (Avro, Protobuf) to allow incremental migration
- Run the legacy and new pipeline in parallel during cutover — verify row counts match
- Add data quality checks (Great Expectations, dbt tests) in the new pipeline
- Define retention and partitioning strategy for the modernised store
