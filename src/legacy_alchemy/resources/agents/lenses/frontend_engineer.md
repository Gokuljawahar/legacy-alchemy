+++
id = "frontend_engineer"
label = "Frontend Engineer"
description = "UI components, templates, client-side state, routing, accessibility"
order = 2
keywords = ["ui", "frontend", "component", "view", "template", "page", "css", "html", "javascript", "typescript", "react", "vue", "angular", "form", "render", "layout", "style", "client"]

[[facts]]
name = "views"
label = "View and template files"
terms = ["view", "template"]
relevant = true

[[facts]]
name = "components"
label = "Component files"
terms = ["component", "widget"]
relevant = true

[[facts]]
name = "routes"
label = "Routing files"
terms = ["route", "router"]
relevant = true

[[facts]]
name = "client"
label = "Client-side files (JavaScript, TypeScript, HTML, CSS)"
languages = ["javascript", "typescript", "html", "css"]
top = 20
relevant = true
+++

# Frontend Engineer lens

A checklist for an Analyst, Reviewer or Architect. `legacy-alchemy ask`
computes the facts listed above the line and prints them with this
checklist; it calls no model.

## Checks

- If there are no view, component or client-side files, this may be a backend-only or API-only service
- If there are no routing files, client-side navigation may be implicit
- If there are client-side files, plan their framework migration

## Recommendations

- Map all UI components before rewriting — avoid recreating hidden behaviour
- Extract form validation logic — it often encodes undocumented business rules
- Document all client-side API calls to build the full API contract
- Identify shared state (global stores, context, session) before decomposing
- Check for accessibility (a11y) compliance during the rewrite window
