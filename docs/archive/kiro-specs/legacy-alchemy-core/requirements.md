# Requirements: legacy-alchemy-core

Evolves the earlier pipeline (see `docs/analysis/pre-platform-reset.md`). Requirements use EARS wording. IDs are referenced by `design.md` and, later, `tasks.md`.

## Decisions carried over from Phase 1 review

| # | Decision |
|---|---|
| D1 | `greet` is dropped. Removed from README (done). No test or Kiro steering text references it (verified by grep). |
| D2 | `relate-db` stays the graph store. The Cypher MCP tool stays. Agents access the graph only through a repository interface. SQLite holds modernization state. |
| D3 | The 17 role agents stay as a lens layer under the Explainer. They are mapped to the six roles. Only provably unused ones are deleted, after confirmation. |
| D4 | Archaeologist, Logic Miner and Spec Writer become personas of Discovery, Explainer and Planner. Their module names, CLI-visible names and steering file names stay. |
| D5 | Ruff and mypy cleanup is Phase 3 task 1, in its own commit, with no behavior change. |
| D6 | No `tree-sitter` in iteration one. Python uses stdlib `ast`. Other languages arrive later behind the parser interface. |
| D7 | `.legacy-alchemy/` is untracked and git-ignored (done; files remain on disk). |

## Glossary

- **Entity**: a module, class, function or method found by a parser.
- **Edge**: a typed relation between entities (`IMPORTS`, `CALLS`, `DEFINES`, `INHERITS`).
- **Handoff**: a structured message from one agent run to the next.
- **Kiro model**: the model and agent mode built into Kiro. It is the only source of LLM reasoning.

## R1. Parser layer

1. WHEN given a source directory, a `LanguageParser` SHALL return a normalized `ParsedProject` containing files, modules, classes, functions, imports, call sites and dependencies, each with file path and start/end line.
2. The system SHALL discover parsers through a registry so that adding a language requires adding one module and no edits to existing files.
3. The system SHALL ship a Python parser built on stdlib `ast` that extracts nested and method-level entities, import statements (absolute and relative), base classes and call sites.
4. IF a file fails to parse, THEN the parser SHALL record a per-file diagnostic and continue with other files.
5. WHEN a file extension has no registered parser, the system SHALL record the file with its language and no entities, and SHALL report the language as "unparsed" in discovery output.
6. Parsers SHALL be deterministic and SHALL NOT call any model or network service.
7. Agents SHALL NOT read and parse source files to derive structure. They SHALL consume parser output. Reading source for excerpts shown to the user is allowed.

## R2. Code graph

1. The system SHALL build a graph from parser output with nodes for modules, classes and functions, and edges for imports, calls, definitions and inheritance.
2. Every node SHALL have a stable identity derived from file path and qualified name, so two functions with the same name in different files are distinct nodes.
3. Every edge SHALL record the line of the originating statement and a resolution status (`exact`, `heuristic` or `unresolved`) with the unresolved name preserved.
4. The graph SHALL be stored in `relate-db` and be rebuildable from the SQL store.
5. Agents and CLI code SHALL access the graph only through a `GraphRepository` interface. Only the relate implementation module SHALL import `relate`.
6. The `la_graph_cypher` MCP tool SHALL keep working, and SHALL run on a read-only graph connection so the engine rejects writes.
7. The system SHALL write to SQLite before relate, and SHALL record unapplied changes so a failed relate write is retried from SQLite.
8. The system SHALL provide one command, `graph rebuild`, that rebuilds the relate graph entirely from SQLite without re-parsing.
9. The system SHALL provide a consistency check comparing generation, per-kind counts, content checksums over node and edge tuples, and a sample of ids between SQLite and relate. The checksum SHALL detect an edge that was redirected while the counts stayed equal.
10. WHEN the consistency check reports `diverged`, or a retry fails, `ask` and the MCP graph read tools SHALL report the mismatch and the repair command instead of answering.
11. The system SHALL recover from a process killed at any point between the SQLite commit and the end of the relate write, without manual steps beyond running a normal graph-using command.
12. Performance budgets for parse, resolve, rebuild and the `ask` consistency check SHALL be set from measurements on a real repository, not from synthetic data.
13. The system SHALL apply each relate update (data and generation) in a single transaction, so that after any crash relate holds either the complete old state or the complete new state.
14. WHEN files are unchanged (same `sha256`), a re-run SHALL NOT re-parse them and SHALL update only the affected graph nodes and edges.

## R3. State store

1. The system SHALL store state in SQLite by default behind a repository interface, with tables for: projects, source files, parsed entities, edges, modernization tasks, task dependencies, agent runs, and decisions/notes.
2. Schema changes SHALL be applied by ordered, versioned migrations, and SHALL be idempotent.
3. WHEN opening an existing `state.db` at schema version 2, the system SHALL migrate it forward without losing `modules`, `business_rules`, `pipeline` or `agent_memory` data.
4. Application code outside the repository implementation SHALL NOT issue SQL directly.
5. A caller SHALL be able to open the store as a context manager that commits or rolls back and always closes.

## R4. Agent layer

1. The system SHALL define six agents: Discovery, Explainer, Planner, Migrator, Verifier and Orchestrator, each with a responsibility, allowed tools, input contract and output contract.
2. WHEN an agent run starts and finishes, the system SHALL record it in `agent_runs` with input, output, status and parent run.
3. The system SHALL validate every handoff payload against its contract and reject malformed payloads with an error naming the failing field.
4. The Orchestrator SHALL route a request to exactly one first agent and SHALL record each subsequent handoff with a parent link.
5. The Migrator SHALL execute only tasks in status `approved` and SHALL execute one task at a time.
6. The Verifier SHALL run after every Migrator run and SHALL record pass or fail with evidence. A failed verification SHALL set the task to `failed` and block dependents.
7. The 17 role agents SHALL be exposed as named lenses of Explainer, Planner or Verifier according to the mapping in `design.md`, and `ask --role` and `ask --list-roles` SHALL keep working.

## R5. Kiro integration

1. Each agent SHALL have a steering file in `.kiro/steering/` stating its role, conventions, allowed MCP tools and output format.
2. All LLM reasoning SHALL happen in the Kiro model, either in chat/agent mode or in a Kiro-run hook. The Python package SHALL contain no LLM provider SDK, API key handling or HTTP call to an LLM endpoint.
3. The MCP server SHALL expose tools for the new capabilities (entity lookup, call graph, source excerpt, task plan/read/update, agent-run recording) in addition to the existing 13 tools.
4. Code-level modernization steps SHALL be expressed as task records plus steering and spec guidance, and SHALL NOT be hand-written rewrite scripts in `src/`.
5. Hooks SHALL be provided for: re-parsing on source save and running tests on test-file save.
6. The steering content installed by `legacy-alchemy install` SHALL come from files shipped in the package, not from strings duplicated in Python.

## R6. Query interface

1. `legacy-alchemy ask "<question>"` SHALL route through the Orchestrator and return an answer in which every claim about code carries a `path:line` reference.
2. WHEN the Kiro model is not available to the command, `ask` SHALL still return a deterministic evidence report: matched entities, their `path:start-end`, source excerpts, callers and callees, and the suggested agent and steering to hand it to.
3. `ask` SHALL NOT fail with a traceback when the project is not initialised or analysed. It SHALL print the next command to run.
4. `ask --role`, `--list-roles`, `--max-roles` and `--no-save` SHALL keep their current behavior.

## R7. Developer workflow

1. The README SHALL contain a "How to contribute" section covering: add a parser, add an agent, add a steering file, add a migration, add a CLI command, run the full pipeline locally.
2. A new parser SHALL be testable with a shared conformance test suite that every registered parser runs.
3. `pytest`, `ruff check src tests` and `mypy src` SHALL pass on the default branch.

## R8. Compatibility and safety

1. The commands `init`, `info`, `analyze`, `status`, `spec`, `search`, `install`, `ask`, `--help` and `--version` SHALL keep working, and the existing 21 tests SHALL pass unchanged except where D1 applies.
2. The system SHALL NOT add a dependency without the user's prior approval.
3. The Migrator SHALL work on a git branch or a clean working tree, SHALL NOT run destructive git commands, and SHALL NOT modify files outside the task's declared scope.

## Non-goals (iteration one)

- Parsers other than Python.
- Automatic execution of the Migrator without per-task approval.
- Multi-project management in one working directory (the schema allows it, the CLI does not expose it).
- A web UI.

## Open questions

| # | Question | Default if unanswered |
|---|---|---|
| Q1 | RESOLVED: no shell-out. `ask` prints evidence plus a paste-ready prompt. Revisit if the Kiro CLI flags are verified. | |
| Q2 | RESOLVED: create `archaeologist.md`, `logic-miner.md`, `spec-writer.md`. | |
| Q3 | RESOLVED: `state.db` stays ignored. | |
| Q4 | RESOLVED conditionally: dual storage accepted with write order, rebuild, consistency check and refusal to answer from stale data (R2.7 to R2.10, design §4.1). | |
| Q6 | Benchmark repository. Proposed: **Django** at a pinned release tag, a large, well-known Python codebase with a test suite. I have not checked its line count or cloned it. The benchmark task records the commit SHA and fails if it has under 50,000 Python lines. Veto or replace it. | Django, pinned tag. |
| Q5 | RESOLVED: relate batching spike done (design §3). | |
