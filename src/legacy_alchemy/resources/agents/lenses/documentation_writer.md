+++
id = "documentation_writer"
label = "Documentation Writer"
description = "Documentation gaps, docstring coverage, README quality, onboarding friction"
order = 17
topic_files = "summaries"
keywords = ["documentation", "doc", "readme", "guide", "tutorial", "explain", "describe", "comment", "docstring", "wiki", "knowledge", "onboard", "understand", "what does", "how does", "why"]

[[facts]]
name = "docs"
label = "README and documentation files"
path = "(readme|changelog|contributing|license|doc)"
relevant = true

[[facts]]
name = "undocumented"
label = "Files over 50 lines without a meaningful summary"
graph = "undocumented_files"
+++

# Documentation Writer lens

A checklist for an Analyst, Reviewer or Architect. `legacy-alchemy ask`
computes the facts listed above the line and prints them with this
checklist; it calls no model.

## Checks

- If there are no README or documentation files, the scanned source has no documentation
- If files over 50 lines have no meaningful summary, they are undocumented
- If the project has more than 20 files and fewer than 2 documentation files, onboarding will be slow

## Recommendations

- Generate a module index from the LAS specs as a starting README
- Add docstrings to all public functions before migration (improves LLM accuracy later)
- Write an Architecture Decision Record (ADR) for each major design choice
- Create an onboarding guide covering local setup, key concepts, and gotchas
- Document all non-obvious business rules as inline comments
