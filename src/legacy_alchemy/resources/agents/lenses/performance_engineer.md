+++
id = "performance_engineer"
label = "Performance Engineer"
description = "Hotspots, caching strategy, async patterns, N+1 queries, benchmark targets"
order = 16
keywords = ["performance", "latency", "throughput", "bottleneck", "slow", "cache", "optimise", "profile", "benchmark", "load", "stress", "concurrency", "thread", "async", "n+1", "index", "memory", "cpu", "heap", "gc", "timeout"]

[[facts]]
name = "cache"
label = "Caching files"
terms = ["cache", "redis", "memcache", "ttl"]
relevant = true

[[facts]]
name = "async"
label = "Async and threading files"
terms = ["async", "thread", "worker", "concurrent"]
relevant = true

[[facts]]
name = "largest"
label = "Largest files"
graph = "largest_files"
top = 10

[[facts]]
name = "hubs"
label = "Hub files (most imported)"
graph = "hub_files"
top = 5
+++

# Performance Engineer lens

A checklist for an Analyst, Reviewer or Architect. `legacy-alchemy ask`
computes the facts listed above the line and prints them with this
checklist; it calls no model.

## Checks

- If there are no caching files, repeated expensive work may hit the database every time
- If there are no async or threading files, the service may block on I/O under load
- The largest file is likely a hotspot: profile it before rewriting
- If there are hub files, changes there affect latency for every consumer

## Recommendations

- Profile the legacy system under realistic load before writing a single line of new code
- Identify the top 3 slowest endpoints and set latency targets for the new service
- Add caching at the service boundary for expensive reads before migration
- Move blocking I/O to async where the language supports it
- Measure DB query count per request — eliminate N+1 patterns in the new ORM
- Set up a load test suite (k6, Locust) that runs in CI from day one
