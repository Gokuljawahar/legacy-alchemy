+++
id = "solution_architect"
label = "Solution Architect"
description = "System boundaries, coupling analysis, decomposition strategy, integration points"
order = 4
default = 1
keywords = ["architecture", "design", "system", "module", "boundary", "layer", "coupling", "cohesion", "dependency", "pattern", "structure", "microservice", "monolith", "decompose", "refactor", "interface", "contract", "integration", "component", "service", "domain"]

[[facts]]
name = "hubs"
label = "Hub files (most imported)"
graph = "hub_files"
top = 10
relevant = true

[[facts]]
name = "isolated"
label = "Isolated files (no imports either way)"
graph = "isolated_files"
+++

# Solution Architect lens

A checklist for an Analyst, Reviewer or Architect. `legacy-alchemy ask`
computes the facts listed above the line and prints them with this
checklist; it calls no model.

## Checks

- For each of the top 3 hub files: a change there breaks every file that imports it (its fan-in)
- If the project statistics show one component and more than 10 files, coupling is high and the code is hard to decompose
- If there are isolated files, they are dead code or entry points: find out which
- If the project statistics show 0 dependencies, the code base is polyglot or import resolution failed

## Recommendations

- Draw the dependency graph before designing the target architecture
- Start decomposition from hub files — define stable interfaces for them first
- Identify bounded contexts using the connected-components view
- Enforce layering (data → service → controller) with linting rules in the new codebase
- Move isolated files last — verify they're not hidden entry points (e.g. cron scripts)
