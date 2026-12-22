+++
id = "api_designer"
label = "API Designer"
description = "API contract extraction, versioning strategy, breaking-change analysis"
order = 15
keywords = ["api", "rest", "graphql", "grpc", "openapi", "swagger", "contract", "endpoint", "route", "versioning", "pagination", "rate limit", "request", "response", "payload", "schema", "interface", "consumer"]

[[facts]]
name = "routes"
label = "Route files"
terms = ["route", "router", "endpoint", "url"]
relevant = true

[[facts]]
name = "endpoints"
label = "Files defining REST-verb symbols (get, post, put, patch, delete, list, create, update, remove)"
symbol = "^(get|post|put|patch|delete|list|create|update|remove)"
top = 40
relevant = true
+++

# API Designer lens

A checklist for an Analyst, Reviewer or Architect. `legacy-alchemy ask`
computes the facts listed above the line and prints them with this
checklist; it calls no model.

## Checks

- If there are no route files and no REST-verb symbols, the service may have no HTTP interface, or its routes are undocumented
- If there are REST-verb symbols, they are inferred endpoints: verify each against the actual routes
- If no route or endpoint file has `version` in its path, there is no API versioning, and breaking changes will reach every consumer at once

## Recommendations

- Generate an OpenAPI spec from the inferred endpoints before rewriting
- Introduce API versioning (URL prefix /v1/ or header) from the first endpoint
- Define backward-compatibility rules before migration — agree with consumers first
- Add consumer-driven contract tests (Pact) to prevent breaking changes
- Document pagination, error response format, and rate limits in the OpenAPI spec
