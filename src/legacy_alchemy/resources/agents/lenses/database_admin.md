+++
id = "database_admin"
label = "Database Administrator"
description = "Schema design, query performance, migration safety, index strategy, data integrity"
order = 11
keywords = ["database", "dba", "sql", "query", "index", "schema", "table", "migration", "transaction", "deadlock", "performance", "backup", "replication", "sharding", "partition", "vacuum", "explain", "stored procedure", "trigger", "view", "constraint"]

[[facts]]
name = "migrations"
label = "Migration files"
path = "(migrat|alembic)"
relevant = true

[[facts]]
name = "connections"
label = "Database connection files"
terms = ["database", "connection", "session", "transaction"]
relevant = true

[[facts]]
name = "queries"
label = "Query and repository files"
terms = ["query", "repository", "dao"]
+++

# Database Administrator lens

A checklist for an Analyst, Reviewer or Architect. `legacy-alchemy ask`
computes the facts listed above the line and prints them with this
checklist; it calls no model.

## Checks

- If there are migration files, test all of them on a copy of production data
- If there are no migration files, schema changes may be applied by hand
- If there are no query or repository files, SQL may be scattered across business logic
- If there are database connection files, verify the connection pooling strategy

## Recommendations

- Back up production data before running any migration
- Test all migrations on a full copy of production data, not just fixtures
- Add a centralised query layer (repository pattern) in the new codebase
- Review index strategy — missing indexes are the most common legacy performance issue
- Define a data retention policy before migration to avoid copying stale data
- Use `EXPLAIN ANALYZE` on critical queries in the legacy system before rewriting
