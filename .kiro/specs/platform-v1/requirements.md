# Requirements: platform-v1

Design: #[[file:docs/ARCHITECTURE.md]]. This spec replaces tasks T7 to T21 of `legacy-alchemy-core`. Its completed work (T1 to T6) is kept. Where the two conflict, this one applies.

## R1 Platform
1. The CLI and MCP server SHALL work on Linux, macOS and Windows with Python 3.11+.
2. All text files the tool writes SHALL be UTF-8 with an explicit encoding argument.
3. The package SHALL NOT depend on an LLM SDK or call an LLM endpoint.

## R2 Indexing
1. Every language SHALL produce the single model in `core/model.py`.
2. WHEN a language is added through a catalog entry, query file and fixtures, no existing Python file SHALL need to change.
3. IF a file does not parse fully, THEN it SHALL be marked partial and its missing symbols reported as unknown.
4. Every edge SHALL carry a line, a resolution label and a reason code.
5. WHEN files are unchanged, re-analysis SHALL NOT parse them again.
6. IF the process dies during indexing, THEN the store SHALL hold either the complete old index or the complete new one.

## R3 Queries
1. Product reads SHALL use SQLite only.
2. Every answer about code SHALL include `path:start-end`.
3. MCP results SHALL be paged and SHALL state when they are truncated.

## R4 Hosts
1. `install <host>` SHALL preserve unrelated configuration and back up any file it changes.
2. IF a configuration file cannot be parsed, THEN `install` SHALL stop without modifying it.
3. `--dry-run` SHALL show the changes and write nothing.
4. `uninstall <host>` SHALL remove only what `install` added.
5. Written configuration SHALL NOT contain absolute virtual-environment paths by default.

## R5 Specs
1. A rule without a valid citation SHALL be rejected with an error naming the rule.
2. WHEN source changes, dependent specs SHALL become stale.
3. The system SHALL trace a rule to its source, capability, tasks and tests.
4. Every accepted rule SHALL belong to a capability or be excluded with a reason before a plan can be approved.

## R6 Coordination
1. Two workers SHALL never hold the same work item at the same time.
2. WHEN a lease expires, the item SHALL return to the queue and submissions with the old lease SHALL be rejected.
3. Submissions SHALL be validated against the agent's contract, and errors SHALL name the failing field.
4. An agent run SHALL NOT review its own output.
5. After three failed submissions or two rejected reviews, an item SHALL need a human.
6. Approval SHALL NOT be available as an MCP tool.

## R7 Migration
1. The Migrator SHALL only work on an approved task.
2. IF a diff leaves the task's scope, THEN verification SHALL fail.
3. A task SHALL be `done` only with a passing Verifier run that states its evidence level.
