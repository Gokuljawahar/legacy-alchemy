+++
id = "tech_lead"
label = "Tech Lead"
description = "Modernisation roadmap, risk/effort matrix, migration strategy, team guidance"
order = 14
always = true
keywords = ["modernise", "migrate", "rewrite", "refactor", "strategy", "approach", "plan", "roadmap", "priority", "risk", "effort", "timeline", "team", "tech debt", "legacy", "overview", "summary", "where do i start", "how to", "what should"]

[[facts]]
name = "hubs"
label = "Hub files (most imported)"
graph = "hub_files"
top = 5

[[facts]]
name = "tests"
label = "Test files"
path = "test"
+++

# Tech Lead lens

A checklist for an Analyst, Reviewer or Architect. `legacy-alchemy ask`
computes the facts listed above the line and prints them with this
checklist; it calls no model.

## Checks

- If the project has more than 50,000 lines, use the strangler-fig pattern, not a big-bang rewrite
- If there are more than 3 dependencies per file, decomposition needs interfaces first
- If test files are fewer than 20% of all files, migration risk is high without more tests
- If the project statistics show one component and more than 10 files, plan service boundaries before writing code
- The top hub file is imported by the most files: migrate it last

## Recommendations

- Start with the strangler-fig pattern — wrap legacy endpoints and migrate incrementally
- Phase 1: Write characterisation tests on the hub modules listed under the facts
- Phase 2: Extract and stabilise shared utilities into an internal library
- Phase 3: Migrate leaf modules (low fan-in) first to build confidence
- Phase 4: Migrate hub modules last; the most imported one is the highest risk
- Run legacy and new systems in parallel until 100% traffic is migrated
- Define a 'done' checklist: tests, docs, monitoring, runbook, rollback plan
