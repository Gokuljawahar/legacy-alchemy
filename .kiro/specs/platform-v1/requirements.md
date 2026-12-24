# Requirements: platform-v1

Design: #[[file:docs/ARCHITECTURE.md]]. This spec replaces tasks T7 to T21 of `legacy-alchemy-core`. Its completed work (T1 to T6) is kept. Where the two conflict, this one applies.

## R1 Platform
1. The CLI and MCP server SHALL work on Linux, macOS and Windows with Python 3.11+.
2. All text files the tool writes SHALL be UTF-8 with an explicit encoding argument.
3. Our code SHALL NOT import an LLM SDK or call an LLM endpoint. Hosted tracing in LangGraph SHALL be off unless the user opts in.

## R2 Indexing
1. Every language SHALL produce the single model in `core/model.py`.
2. WHEN a language is added through a catalog entry, query file and fixtures, no existing Python file SHALL need to change.
3. IF a file does not parse fully, THEN it SHALL be marked partial and its missing symbols reported as unknown.
4. Every edge SHALL carry a line, a resolution label and a reason code.
5. WHEN files are unchanged, re-analysis SHALL NOT parse them again.
6. IF the process dies during indexing, THEN the store SHALL hold either the complete old index or the complete new one.
7. The product SHALL parse legacy languages only (ARCHITECTURE.md section 1). Python, Java and .NET are migration targets, not sources.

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

## R6 Workflow
1. The workflow SHALL run on LangGraph, with no custom queue or lease code.
2. The number of agents running at once SHALL NOT exceed `--workers`.
3. WHEN a run is resumed after a crash, finished modules SHALL NOT be processed again.
4. Agent output SHALL be validated against its contract, and errors SHALL name the failing field.
5. An agent run SHALL NOT review its own output.
6. After three invalid outputs or two rejected reviews, a module SHALL need a human, and the rest of the run SHALL continue.
7. Approval SHALL NOT be available as an MCP tool.
8. Agents SHALL run with the least access their role needs.

## R7 Migration
1. The Migrator SHALL only work on an approved task.
2. IF a diff leaves the task's scope, THEN verification SHALL fail.
3. A task SHALL be `done` only with a passing Verifier run that states its evidence level.

## R8 User control
1. `status` SHALL show the stage, the state of every module and the next approval.
2. `estimate` SHALL show a cost range and its assumptions before any agent starts.
3. The system SHALL record usage per stage, module and agent. Unreported usage SHALL be shown as unknown.
4. WHEN the budget is reached, no new agent SHALL start.
5. `impact` SHALL separate certain from likely effects and SHALL state what it cannot see.
6. Every approval, rejection and change SHALL be recorded with its author, time and reason.

## R9 Session
1. `legacy-alchemy` without arguments SHALL open an interactive session in a terminal, and SHALL print help and exit when there is no terminal.
2. Opening a session SHALL NOT start an agent.
3. The user SHALL be able to ask questions while a workflow runs.
4. The Guide SHALL have read-only tools only, and SHALL NOT start work or approve; it may propose a command that the user confirms.
5. The session engine SHALL NOT depend on a user interface.
6. Screens SHALL follow `docs/design/`, work at 80 by 24 with the keyboard alone, and SHALL NOT use colour as the only sign.
7. A spec SHALL have one record, in the store; every screen, command and MCP tool SHALL show that record.

## R10 Plug-ins
1. WHEN a language is added as a folder or an installed package, no kernel file SHALL need to change.
2. The kernel SHALL NOT name a language or an agent.
3. IF a plug-in fails to load, THEN it SHALL be skipped with a message, and the rest SHALL work.
