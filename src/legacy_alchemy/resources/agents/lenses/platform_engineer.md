+++
id = "platform_engineer"
label = "Platform Engineer"
description = "Developer experience, shared libraries, internal tooling, golden-path setup"
order = 13
keywords = ["platform", "developer experience", "dx", "sdk", "library", "framework", "tooling", "scaffold", "boilerplate", "template", "shared service", "golden path", "paved road", "internal", "developer portal", "service mesh", "service catalog"]

[[facts]]
name = "shared"
label = "Shared and utility files"
terms = ["shared", "common", "util", "helper", "lib"]
relevant = true

[[facts]]
name = "hubs"
label = "Hub files imported by more than 2 files"
graph = "hub_files"
top = 10
min_fan_in = 3
relevant = true
+++

# Platform Engineer lens

A checklist for an Analyst, Reviewer or Architect. `legacy-alchemy ask`
computes the facts listed above the line and prints them with this
checklist; it calls no model.

## Checks

- If there are shared and utility files, they are candidates for an internal SDK
- If there are hub files imported by more than 2 files, consider promoting them to a shared library

## Recommendations

- Extract shared utilities into a versioned internal package before migration
- Build a service template / golden path for new services to follow
- Provide a local development setup script (devcontainer or Makefile) for the new service
- Define an internal API style guide before writing new endpoints
- Set up a developer portal entry for the modernised service on day one
