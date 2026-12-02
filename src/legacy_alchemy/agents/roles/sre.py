"""SRE (Site Reliability Engineer) role agent."""

from __future__ import annotations

from legacy_alchemy.agents.roles.base import Finding, RoleAgent


class SRE(RoleAgent):
    role = "sre"
    role_label = "Site Reliability Engineer"
    trigger_keywords = [
        "sre",
        "reliability",
        "observability",
        "monitoring",
        "alert",
        "log",
        "metric",
        "trace",
        "slo",
        "sla",
        "latency",
        "error rate",
        "health",
        "uptime",
        "incident",
        "on-call",
        "runbook",
        "chaos",
        "resilience",
        "circuit breaker",
        "retry",
        "timeout",
        "rate limit",
    ]
    description = (
        "Observability gaps, SLO coverage, error handling, resilience patterns"
    )

    def analyse(self, question: str, topic: str) -> Finding:
        log_files = (
            self._files_touching("log")
            + self._files_touching("logger")
            + self._files_touching("audit")
            + self._files_touching("trace")
        )
        metric_files = (
            self._files_touching("metric")
            + self._files_touching("monitor")
            + self._files_touching("health")
            + self._files_touching("telemetry")
        )
        error_files = (
            self._files_touching("error")
            + self._files_touching("exception")
            + self._files_touching("retry")
            + self._files_touching("fallback")
        )
        topic_files = self._files_touching(topic) if len(topic) > 3 else []

        # Find timeout/circuit-breaker patterns
        resilience_rows = self._cypher(
            "MATCH (f:File)-[:DEFINES]->(s:Symbol) "
            "WHERE toLower(s.name) =~ "
            "'.*(timeout|circuit|retry|fallback|backoff|bulkhead).*' "
            "RETURN f.path AS path, s.name AS sym"
        )
        resilience_files = [r["path"] for r in resilience_rows]

        concerns: list[str] = []
        if not log_files:
            concerns.append(
                "No logging infrastructure found — production incidents will be hard "
                "to diagnose"
            )
        if not metric_files:
            concerns.append(
                "No metrics/monitoring files detected — SLOs cannot be measured "
                "automatically"
            )
        if not error_files:
            concerns.append(
                "No explicit error-handling files — failures may propagate silently"
            )
        if not resilience_files:
            concerns.append(
                "No resilience patterns (timeout/retry/circuit-breaker) found — "
                "cascading failures are likely"
            )
        if topic_files and not any(f in log_files for f in topic_files):
            concerns.append(f"The {topic} area has no logging coverage")

        recommendations = [
            "Add structured logging (JSON) with correlation IDs before migration",
            "Define SLOs for the modernised service before writing code",
            "Implement health check endpoints (liveness + readiness) in the new "
            "service",
            "Add distributed tracing spans around all external calls",
            "Write runbooks for the top 3 expected failure modes before go-live",
            "Add circuit breakers on all downstream calls to prevent cascade failures",
        ]

        return self._make_finding(
            question,
            topic,
            files=list(dict.fromkeys(topic_files + log_files + metric_files))[:20],
            concerns=concerns,
            recommendations=recommendations,
            metadata={
                "log_files": len(log_files),
                "metric_files": len(metric_files),
                "error_files": len(error_files),
                "resilience_files": len(resilience_files),
            },
        )
