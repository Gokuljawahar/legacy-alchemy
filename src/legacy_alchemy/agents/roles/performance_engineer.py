"""Performance Engineer role agent."""

from __future__ import annotations

from legacy_alchemy.agents.roles.base import Finding, RoleAgent


class PerformanceEngineer(RoleAgent):
    role = "performance_engineer"
    role_label = "Performance Engineer"
    trigger_keywords = [
        "performance",
        "latency",
        "throughput",
        "bottleneck",
        "slow",
        "cache",
        "optimise",
        "profile",
        "benchmark",
        "load",
        "stress",
        "concurrency",
        "thread",
        "async",
        "n+1",
        "index",
        "memory",
        "cpu",
        "heap",
        "gc",
        "timeout",
    ]
    description = (
        "Hotspots, caching strategy, async patterns, N+1 queries, benchmark targets"
    )

    def analyse(self, question: str, topic: str) -> Finding:
        cache_files = (
            self._files_touching("cache")
            + self._files_touching("redis")
            + self._files_touching("memcache")
            + self._files_touching("ttl")
        )
        async_files = (
            self._files_touching("async")
            + self._files_touching("thread")
            + self._files_touching("worker")
            + self._files_touching("concurrent")
        )
        _query_files = (
            self._files_touching("query")
            + self._files_touching("select")
            + self._files_touching("fetch")
        )
        topic_files = self._files_touching(topic) if len(topic) > 3 else []
        hubs = self._graph.hub_files(top_n=5)

        # Largest files = likely most complex = performance risk
        large_rows = self._cypher(
            "MATCH (f:File) RETURN f.path AS path, f.lines AS lines ORDER BY lines "
            "DESC LIMIT 10"
        )
        large_files = [(r["path"], r["lines"]) for r in large_rows]

        concerns: list[str] = []
        if not cache_files:
            concerns.append(
                "No caching layer found — repeated expensive computations may hit the "
                "DB every time"
            )
        if not async_files:
            concerns.append(
                "No async/threading code found — service may block on I/O under load"
            )
        if large_files:
            path, lines = large_files[0]
            concerns.append(
                f"`{path}` has {lines} lines — likely a hotspot, profile it before "
                f"rewriting"
            )
        if hubs:
            concerns.append(
                "Hub files have high coupling — changes here affect latency for all "
                "consumers"
            )

        recommendations = [
            "Profile the legacy system under realistic load before writing a single "
            "line of new code",
            "Identify the top 3 slowest endpoints and set latency targets for the new "
            "service",
            "Add caching at the service boundary for expensive reads before migration",
            "Move blocking I/O to async where the language supports it",
            "Measure DB query count per request — eliminate N+1 patterns in the new "
            "ORM",
            "Set up a load test suite (k6, Locust) that runs in CI from day one",
        ]

        return self._make_finding(
            question,
            topic,
            files=list(dict.fromkeys(topic_files + cache_files + async_files))[:20],
            concerns=concerns,
            recommendations=recommendations,
            metadata={
                "cache_files": len(cache_files),
                "async_files": len(async_files),
                "largest_file": large_files[0] if large_files else None,
            },
        )
