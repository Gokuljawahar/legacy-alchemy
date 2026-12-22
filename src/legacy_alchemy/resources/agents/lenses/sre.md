+++
id = "sre"
label = "Site Reliability Engineer"
description = "Observability gaps, SLO coverage, error handling, resilience patterns"
order = 5
keywords = ["sre", "reliability", "observability", "monitoring", "alert", "log", "metric", "trace", "slo", "sla", "latency", "error rate", "health", "uptime", "incident", "on-call", "runbook", "chaos", "resilience", "circuit breaker", "retry", "timeout", "rate limit"]

[[facts]]
name = "logging"
label = "Logging files"
terms = ["log", "logger", "audit", "trace"]
relevant = true

[[facts]]
name = "metrics"
label = "Metrics and monitoring files"
terms = ["metric", "monitor", "health", "telemetry"]
relevant = true

[[facts]]
name = "errors"
label = "Error-handling files"
terms = ["error", "exception", "retry", "fallback"]

[[facts]]
name = "resilience"
label = "Files defining timeout, retry or circuit-breaker symbols"
symbol = "(timeout|circuit|retry|fallback|backoff|bulkhead)"
+++

# Site Reliability Engineer lens

A checklist for an Analyst, Reviewer or Architect. `legacy-alchemy ask`
computes the facts listed above the line and prints them with this
checklist; it calls no model.

## Checks

- If there are no logging files, production incidents will be hard to diagnose
- If there are no metrics or monitoring files, SLOs cannot be measured automatically
- If there are no error-handling files, failures may propagate silently
- If there are no timeout, retry or circuit-breaker symbols, cascading failures are likely
- If files relevant to the topic are not among the logging files, that area has no logging

## Recommendations

- Add structured logging (JSON) with correlation IDs before migration
- Define SLOs for the modernised service before writing code
- Implement health check endpoints (liveness + readiness) in the new service
- Add distributed tracing spans around all external calls
- Write runbooks for the top 3 expected failure modes before go-live
- Add circuit breakers on all downstream calls to prevent cascade failures
