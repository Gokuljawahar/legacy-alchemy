+++
id = "backend_engineer"
label = "Backend Engineer"
description = "Data models, API surface, DB schemas, service layer, ORM patterns"
order = 1
default = 2
keywords = ["api", "endpoint", "service", "database", "model", "schema", "query", "orm", "migration", "backend", "server", "controller", "repository", "dao", "data", "rest", "graphql", "grpc"]

[[facts]]
name = "models"
label = "Data model files"
terms = ["model", "schema", "entity", "dao"]
relevant = true

[[facts]]
name = "api"
label = "API surface files"
terms = ["controller", "router", "endpoint", "handler"]
relevant = true

[[facts]]
name = "hubs"
label = "Hub files (most imported)"
graph = "hub_files"
top = 5

[[facts]]
name = "migrations"
label = "Migration files"
path = "migrat"
+++

# Backend Engineer lens

A checklist for an Analyst, Reviewer or Architect. `legacy-alchemy ask`
computes the facts listed above the line and prints them with this
checklist; it calls no model.

## Checks

- If there are no data model files, the schema may be undocumented
- If there are no API surface files, the entry points are unclear
- If there are migration files, verify that the schema is up to date
- If a hub file is among the model or API files, changes there have wide impact

## Recommendations

- Define explicit API contracts (OpenAPI / protobuf) before rewriting
- Extract data access into a repository layer if not already present
- Run all DB migrations in a transaction with a rollback plan
- Pin ORM version and audit N+1 query patterns before migration
- If model files were found, rewrite them first: they anchor the schema
