+++
id = "qa_engineer"
label = "QA Engineer"
description = "Test coverage gaps, edge cases, missing contracts, regression risk"
order = 3
keywords = ["test", "qa", "quality", "coverage", "bug", "regression", "unit", "integration", "e2e", "fixture", "mock", "stub", "assert", "spec", "behaviour", "contract", "edge case"]

[[facts]]
name = "tests"
label = "Test files"
path = "(test|spec)"
top = 10
relevant = true

[[facts]]
name = "untested"
label = "Production files no test file imports"
graph = "untested_files"

[[facts]]
name = "mocks"
label = "Mock, stub and fixture files"
terms = ["mock", "stub", "fixture"]
+++

# QA Engineer lens

A checklist for an Analyst, Reviewer or Architect. `legacy-alchemy ask`
computes the facts listed above the line and prints them with this
checklist; it calls no model.

## Checks

- If production files are not imported by any test file, they have no test coverage
- If there are no test files, the code base has no automated tests
- If there are no mock, stub or fixture files, external dependencies may not be isolated in tests
- If a file relevant to the topic is among the untested files, it has no test coverage

## Recommendations

- Write characterisation tests (golden-master) on the legacy code before rewriting
- Identify all external dependencies and add test doubles before migration
- Prioritise contract tests on the API surface — they survive rewrites
- Add mutation testing after achieving basic coverage to find weak assertions
- Track coverage per module in CI to prevent regression during migration
- Add tests first to the untested file listed first under the facts: it is the highest risk
