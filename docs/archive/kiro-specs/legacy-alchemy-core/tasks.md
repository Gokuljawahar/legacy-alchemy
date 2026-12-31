# Tasks: legacy-alchemy-core

> **Superseded.** T1 to T6 are done. T7 to T21 are replaced by [`docs/kiro/`](../../../kiro/README.md). This file is historical; do not start its tasks.

Implements `requirements.md` and `design.md`. Work one task at a time, in order.

## Definition of done (every task)

- Tests written first where practical (pytest). New behaviour has a failing test before the code.
- `pytest`, `ruff check src tests` and `mypy src` pass. The existing 21 tests stay green (R8.1).
- README and this spec reflect what was built. Status below is updated.
- No new dependency without approval. None is planned. Dropping `networkx` or `sqlite-utils` later needs approval.
- Report after the task: what changed, what is left, deviations from the design.

## Known quirks from T3 (pinned by tests, owner task)

| # | Quirk | Disposition |
|---|---|---|
| 1 | `la_analyze` resolved a relative `source` against the server's cwd | **Fixed** after T3, before T4 (`la_analyze` and tests flipped) |
| 2 | Graph paths are relative to the analyze source root, tool docs say `src/models.py` | T7: decide the path format, fix tool docs, update the pinned tests |
| 3 | `ask` routing line ignores `--max-roles` (shows 5, 2 run) | T17 (routing is rewritten there) |
| 4 | `ask --role <unknown>` exited 0 | **Fixed** after T3, before T4 |
| 5 | `search` with an unbalanced FTS5 phrase says "No modules matched" | Backlog (low). Revisit in T6 when state access moves to the repository |
| 6 | `install` silently discards an unparseable `mcp.json`, **losing user data** | T18 (it rewrites `install`): back up to `mcp.json.bak` and warn instead of overwriting. Do not defer past T18 |
| 7 | `ask` cites files with no line numbers | T17 (R6.1) |

## Behaviour-preservation checks

Used for T1 and reusable for any refactor-only task (T14 especially). Checks 2 and 3 become pytest tests in T3. Checks 1 and 4 stay manual.

1. **AST equality.** Hash `ast.dump(ast.parse(src))` per file before and after a formatting or string-wrapping step. Equal hashes prove no value or logic changed. T1 used this to show that 127 long-string splits changed no string. Build a reference tree (`git archive HEAD`, apply only the mechanical tools) and compare the working tree against it, so each step is checked separately from the hand edits.
2. **CLI help snapshot.** Automated in T3 (`tests/test_snapshots.py`).
3. **MCP tool surface.** Automated in T3 (`tests/test_snapshots.py`).
4. **End-to-end run.** `init`, `analyze`, `status`, `search`, `ask --no-save`, `spec list` on a small fixture with old and new code; compare output and generated specs.

## Status

| Task | Status | Commit |
|---|---|---|
| T1 | done | `c6c849a`, floor raised to 3.11 in a follow-up commit |
| T2 | done (committed early, before T1, so T1 stays a pure lint commit) | `172bf45` |
| T3 | done | (this commit) |
| T3 follow-up | quirks 1 and 4 fixed | see `git log` |
| T4 | done | `ecc2c55` |
| T5 | done | `e7adc2b` (prep), then the resolver commit |
| T5 follow-up | self calls that a subclass overrides are `heuristic: may-be-overridden`; mutation check as a script (11 of 11) | `6735bf1` |
| T5 follow-up | interim partial-file marker in `ask` | see `git log` |
| T6 | done | see `git log` (store, migrations 0001-0003, legacy durability fix) |
| T7 to T21 | not started | |

## Order and mapping

Tasks T1–T2, T4, T6–T12, T13, T18–T20 are your list in your order. Tasks marked **added** fill gaps your list does not cover, and each is needed by something that follows it.

| Task | Title | Your list # | Requirements |
|---|---|---|---|
| T1 | Ruff and mypy cleanup | 1 | R7.3 |
| T2 | Confirm `greet` removal and untracking | 2 | D1, D7 |
| T3 | Safety-net tests for untested commands (**added**) | | R8.1 |
| T4 | Parser interface, Python parser, conformance suite | 3 | R1 |
| T5 | Resolver and node identity (**added**) | | R2.1–R2.3 |
| T6 | SQLite migrations 0001–0003 and repositories | 4 | R3 |
| T7 | `GraphRepository` and `relate_repo.py` | 5 | R2.4–R2.6 |
| T8 | Builder write order, `GraphSync.ensure()`, `parse` | 6 | R2.7, R2.11, R2.13, R2.14 |
| T9 | `graph check` | 7 | R2.9 |
| T10 | `graph rebuild` with atomic swap | 8 | R2.8 |
| T11 | Crash tests and redirect test | 9 | R2.11 |
| T12 | Benchmark on a real repository | 10 | R2.12 |
| T13 | Wire `ask` and MCP read tools to the check | 11 | R2.10 |
| T14 | Port shims, roles and lenses to the repositories (**added**) | | R2.5, R4.7 |
| T15 | Agent contracts, run recording, new MCP tools (**added**) | | R4, R5.3 |
| T16 | Modernization tasks, state machine, `plan` CLI (**added**) | | R3.1, R4.5, R4.6 |
| T17 | Orchestrator routing and `ask` evidence report (**added**) | | R6 |
| T18 | Steering files: personas, agents, lenses, install from package | 12 | R5.1, R5.6 |
| T19 | Kiro hooks | 13 | R5.5 |
| T20 | README "How to contribute" | 14 | R7.1 |
| T21 | Lens usage review and deletion proposal (**added**) | | D3 |

T12 stays before T13 on purpose. `ask` must not depend on the check until its budget comes from measurement. T5 sits before T8 because the builder needs resolved edges. T3 sits before the refactors so that changes to `ask`, `search`, `install` and the MCP tools have a safety net.

---

## T1. Ruff and mypy cleanup

Separate commit. No behaviour change.

- Baseline: `ruff check src tests` reports 245 errors (25 auto-fixable), `mypy src` (strict) reports 35 errors in 12 files.
- Apply `ruff check --fix` for the safe fixes. Fix the rest by hand: wrapped long lines, import order, `UP` modernisations, unused names.
- Fix mypy errors with annotations and narrowing, for example the `type[RoleAgent] | None` assignment in `cli.py` and the bare `dict` in `mcp_server.py`. Use `# type: ignore[code]` only with a reason comment, and report each one.
- Do not reformat beyond what lint requires, and do not change logic, names, messages or CLI output.
- Proof of no behaviour change: the 21 tests pass before and after, and `legacy-alchemy --help` plus each subcommand's `--help` are byte-identical before and after (captured to a temp file and diffed).

Done when: both tools report zero errors, the help-output diff is empty, one commit contains only this task.

## T2. Confirm `greet` removal and untracking

- Verify `greet` appears in no source, test, steering or README text (`grep`, outside `docs/analysis` and `.kiro/specs`, which describe the removal).
- Verify `git ls-files` lists nothing under `.legacy-alchemy/`, the directory still exists on disk, and `git check-ignore` matches it.
- The changes were made during Phase 2 and are uncommitted. Commit them in their own commit (`.gitignore`, `README.md`, removal of tracked state files from the index), separate from T1 and from the spec commit.

Done when: the commit exists, the working tree shows no stray changes from this task.

## T3. Safety-net tests for untested commands (added)

`search`, `ask`, `install` and the MCP tools have no tests today, and later tasks change all four.

- Characterisation tests that pin current behaviour, not ideal behaviour: `search` hit and miss, `ask` (multi-agent, `--role`, `--list-roles`, `--no-save`, unknown role, missing init, missing analysis), `install` (writes `mcp.json` and steering, `--force`), and each of the 13 MCP tools called as plain functions on a temp project.
- A guard test that fails if any module under `src/` imports `openai`, `anthropic`, `requests`, `httpx` or `urllib.request` (R5.2). It passes today.
- Record in the test docstrings any current behaviour that looks like a bug. Do not fix it here.
- **Surface snapshots (automated, replaces manual checks 2 and 3 above):** a pytest that captures `--help` for the root and every command and subcommand (discovered by walking the Click tree, so a new command changes the snapshot) and compares it to `tests/snapshots/cli_help.txt`. A second pytest compares MCP tool names, descriptions and input schemas to `tests/snapshots/mcp_tools.json`. A mismatch fails with a diff. Updating a snapshot is deliberate: `UPDATE_SNAPSHOTS=1 pytest tests/test_snapshots.py`, then review the diff in the commit. From T4 onward, any task that changes the CLI or MCP surface updates the snapshot in the same commit.
- The AST check and the fixture end-to-end run stay manual.

Done when: new tests pass on unchanged code. Coverage report included in the task report.

## T4. Parser interface, Python parser, conformance suite

- `parsers/base.py`: the frozen dataclasses from design §2 (`Span`, `Entity`, `ImportRef`, `CallSite`, `Dependency`, `Diagnostic`, `ParsedFile`, `ParsedProject`) and the `LanguageParser` protocol. Round-trip `to_dict`/`from_dict` tests.
- `parsers/registry.py`: `@register`, `pkgutil` discovery of `parsers/languages/`, entry-point group `legacy_alchemy.parsers`, `get_parser_for(path)`, duplicate-extension error naming both modules. Test with a throwaway parser module dropped into a temp package.
- `parsers/languages/python.py`: stdlib `ast`. Modules, classes, functions, methods, nested scopes, spans from `lineno`/`end_lineno`, signature, docstring, decorators, bases, absolute and relative imports with `level`, call sites (`Name` and dotted `Attribute`; others `<dynamic>`), dependency classification via `sys.stdlib_module_names`.
- `SyntaxError` becomes a `Diagnostic` and parsing continues (R1.4). Unparsed extensions yield a file with no entities (R1.5).
- `tests/parsers/test_conformance.py` parametrised over registered parsers, fixtures with `expected.json`, run with network access blocked (R1.6).
- `scanner.py` delegates Python parsing to the registry. The 15-language extension table moves to `languages/_extensions.py`. The scanner's existing outputs and the 21 tests stay unchanged.

Done when: the conformance suite passes for Python, `scanner.scan` output is unchanged for the existing fixtures, nothing outside `parsers/` calls `ast` for structure.

## T5. Resolver and node identity (added)

- `graph/resolver.py`, pure functions, no relate and no SQLite. Input `ParsedProject`, output resolved entities and edges with `node_id = relative_path::qualified_name`.
- Imports: exact module-index match, relative imports through `level`, otherwise `unresolved` with the text kept. The fuzzy `endswith` fallback is not carried over.
- Calls: scope name, `self.`/`cls.`, import alias, `module.func`, then unique project-wide name as `heuristic`. Everything ambiguous or dynamic stays `unresolved` (R2.3).
- Tests include the two-`main` case (distinct nodes), a relative import, an aliased import, a method call through `self`, an ambiguous name, and a dynamic call.

Done when: resolver tests pass and two same-named functions in different files get distinct ids.

As built: see design.md "Resolution (as built in T5)". Beyond the plan: `graph.py` became the `graph/` package (`legacy.py` plus a lazy `__init__`), the T4 parser-side dependency classification was removed, accuracy tests assert label and reason for each refusal case, and committed expected-output tests pin `search`, `ask`, `status` and MCP output before T8 changes it.

## T6. SQLite migrations 0001–0003 and repositories

- `store/migrations/` runner: ordered `NNNN_name.sql`, one transaction each, `meta.schema_version` plus `schema_migrations(version, name, applied_at, checksum)`, automatic `state.db.bak-v<from>` copy before any migration (R3.2).
- Edges carry the resolver's output: `edges` gets `reason TEXT` and `candidates_json TEXT`, and `resolution` is `exact|heuristic|unresolved`. `entities` gets `node_id` (unique, `path::qualified_name` with `#n` for redefinitions) and `source_files` gets `parse_status` (`parsed|partial|unparsed`) next to `diagnostics_json`. `dependencies` is a table of resolver `Dependency` rows (`kind` in `internal|stdlib|third_party|unresolved`, `target_path`, `line`, `resolution`).
- `0001` and `0002` reproduce today's schema with `IF NOT EXISTS`. A database already at version 2 skips them. `0003` adds `projects`, `source_files`, `entities`, `edges`, `mod_tasks`, `task_deps`, `agent_runs`, `decisions`, `graph_state`, `graph_pending` with the indexes in design §4.
- Tests: fresh database reaches v3, a fixture v2 database (with `modules`, `business_rules`, `agent_memory` rows) migrates with all rows intact, a second run is a no-op, the backup file is written, a failing migration rolls back.
- `store/base.py` protocols and `store/sqlite.py` on stdlib `sqlite3` (WAL, `busy_timeout`, parameterised SQL only, context-manager commit/rollback/close, R3.5). Repositories: projects, files, entities, edges, tasks, runs, decisions. `MigrationState` keeps working on the same file.

Done when: a database created by the current released code opens, migrates and passes the 21 tests.

## T7. `GraphRepository` and `relate_repo.py`

- `graph/base.py` with the protocol from design §3, and `graph/relate_repo.py` as the only module importing `relate`. A guard test enforces this (R2.5).
- Schema per design §3: `Module`, `Class`, `Function`, `Meta`, edges `DEFINES`, `IMPORTS`, `CALLS`, `INHERITS`. Keep the `File` label as a second label on `Module`.
- `read_cypher` opens its own `read_only=True` connection. Test: a write statement raises and changes nothing (R2.6). The `la_graph_cypher` MCP tool routes through it.
- A fake in-memory `GraphRepository` for tests of later tasks.

Done when: repository tests pass against relate in `tmp_path`, `la_graph_cypher` tests from T3 still pass.

## T8. Builder write order, `GraphSync.ensure()`, `parse`

- `graph/builder.py`: compare `sha256` with `source_files`, parse only new or changed files, remove deleted ones (R2.14).
- Use the T6 store: `files.upsert` (with `parse_status` and diagnostics), `entities.replace_for_file`, `edges.replace_all`, and the `dependencies` table, inside one store session. `tests/store/test_resolver_roundtrip.py` already shows the mapping from `ResolvedProject`; move it into the builder and keep the test.
- Write order per design §4.1: one SQLite transaction (entities, edges, generation bump, `status='dirty'`, `graph_pending` rows), then **one relate transaction** (delete the paths' nodes, `UNWIND` batches of 2,000, `Meta.generation`, a single commit), then clear pending and set `synced`. No per-batch commits.
- Remove the interim partial-file marker: `FileNode.parse_error`, the `parse_partial:` entries in `agent_memory`, `MigrationState.partial_files()` and its use in `ask` give way to `parse_status` and diagnostics stored with the file. `tests/test_partial_files.py` keeps passing against the new source, so the visible behaviour is unchanged.
- The builder consumes `graph.resolver.resolve()` output. It does not read any parser-side dependency or classification (those were removed in T5). A module node is written for every scanned file, including unparsed languages, and `parse_status` and diagnostics are persisted with the file.
- **Output review.** Switching `analyze` to the builder changes ids and data behind `search`, `ask`, `status` and the MCP tools. `tests/expected/` and `tests/test_expected_output.py` pin today's output. Regenerate them in the T8 commit and list every changed file and why in the commit message. Known changes to expect: classes stored as kind `class` (today `function`), node ids `path::qualified_name`, methods and nested symbols appearing, call edges, graph paths.
- `GraphSync.ensure()`: re-apply pending paths from SQLite when `dirty`, fail with the repair command after two failed attempts. Missing or corrupt relate store falls through to the rebuild path in T10.
- New command `parse [--changed]`. `analyze` calls the builder instead of `graph.build`, with unchanged stages and output.
- Tests: first build, no-op rebuild skips parsing, one changed file updates only its nodes, a failing relate write leaves `dirty` and `ensure()` repairs it. The crash-window tests come in T11.

Done when: `analyze` produces the same specs and statuses as before on the test fixtures, and a second run parses zero files.

## T9. `graph check`

- `GraphSync.verify()` and `legacy-alchemy graph check [--seed N]` return `ok`, `stale` or `diverged` with the reasons.
- Compares generation, per-label and per-kind counts, the SHA-256 over sorted node tuples `(id, label, path, start_line, end_line)` and edge tuples `(src_id, kind, dst_id, line, resolution)` computed the same way from both stores, and a 200-id and 200-edge sample (smallest hash of `id + seed`) used to name differing ids.
- Exit code non-zero for `stale` and `diverged`.
- Tests: `ok` on a fresh build, `stale` when generation lags, `diverged` for a deleted edge, a **redirected edge with equal counts** (the sample alone passes), and a changed `resolution`.

Done when: all five divergence cases are asserted, including that the redirect is caught only by the checksum.

## T10. `graph rebuild` with atomic swap

- Build into `code.rl.new` from SQLite with no re-parse, then `os.replace()` over `code.rl`. A stale `.new` file from an earlier crash is removed at the start. `verify()` runs after the swap.
- Same function backs `ensure()` when the relate store is missing or corrupt.
- Tests: delete `code.rl`, rebuild, `graph check` returns `ok`. **Kill a rebuild child process mid-build**: `code.rl` is untouched and the next rebuild succeeds.

Done when: both tests pass.

## T11. Crash tests and redirect test

Implements design §4.2, run in subprocesses with `os._exit(137)`, marked `slow`.

- Case A: killed on entry to `replace_files`. SQLite new, `dirty`, pending present, relate exactly old.
- Case B: killed after the delete and the first `UNWIND` batch, before commit. The invariant is that relate is exactly the old state or exactly the new state, never a mix. A third outcome fails the test.
- Case C: killed after the relate commit, before pending is cleared. Relate new, SQLite `dirty`, recovery is a no-op in effect.
- For A and B, assert relate differs from SQLite before recovery. After `ask`-driven `ensure()` for each case: `synced`, no pending, `graph check` `ok`.
- The redirect test lives here as well as in T9 only if T9 did not already cover it end to end through `ask`. Otherwise skip the duplicate and say so in the report.

Done when: A, B, C pass and fail when the builder is changed to commit per batch (checked once by temporarily breaking the builder).

## T12. Benchmark on a real repository

- Clone the proposed repository (Django) at a pinned tag outside this repo. Record the commit SHA and the Python line count. Fail the task if the count is under 50,000. If the user vetoes Django (Q6), use the replacement.
- Record per phase: scan and hash, parse, resolve, SQLite write, relate write, `graph rebuild`, single-transaction incremental update at 1%, 10% and 50% of files changed, `graph check` including checksums on both stores, the `ask` check cost on a file-backed SQLite with a cold cache, and peak memory.
- Write `docs/analysis/benchmarks.md` with the machine, the commands and the raw numbers. Compare with the spike estimates (5 s rebuild, 40 ms check, 0.9 s relate checksum) and say where they were wrong.
- Set budgets at 1.5 times the measured values. Set the incremental-versus-rebuild threshold from the 1/10/50% results. Record both in `design.md` §4.2. Add a non-blocking benchmark test that warns above budget.
- **Stop for review** with the numbers before T13. The budgets are the user's decision to accept.

Done when: `benchmarks.md` exists, the budgets are recorded, and the user has seen them.

## T13. Wire `ask` and MCP read tools to the check

- `ask` and the MCP graph read tools call the cheap check (generation and counts) before answering. `stale` triggers `ensure()`. `diverged` or a failed retry prints the mismatch and `graph rebuild` and does not answer (R2.10).
- Use the T12 budget. If the measured `ask` check exceeds it, switch `ask` to the generation-only fallback and keep counts in `graph check`.
- Tests: `stale` repaired transparently, `diverged` refuses, the documented limitation holds (a redirected edge with equal counts is not noticed by `ask`).

Done when: the T3 `ask` tests still pass and the new refusal tests pass.

## T14. Port shims, roles and lenses to the repositories (added)

- `MigrationState` becomes a thin shim over the store. Then remove `state.py` from `SQL_IMPORT_ALLOWED` and `state.py` and `agents/orchestrator.py` from `RAW_DB_ACCESS_ALLOWED` in `tests/store/test_no_sql_outside_store.py` (the test fails until the entries are deleted). Dropping `sqlite-utils` after that needs the user's approval.
- `CodeGraph` and `MigrationState` become thin shims over the repositories. Public methods and the 21 plus T3 tests stay green.
- `RoleAgent` gets `parent_agent` (mapping in design §5) and uses `GraphRepository` instead of `_cypher`. All 17 roles stay. `ask --role` and `--list-roles` unchanged, `--list-roles` also shows the parent agent.
- `ModuleStatus` and `PipelineStatus` are `(str, Enum)` with a `noqa: UP042`, because `StrEnum` changes `str()` and `format()` output. When `MigrationState` is ported, decide whether to switch to `StrEnum` and check every place that formats a status.
- Drop the `Symbol` label once no role queries it. Update the steering schema text.

Done when: no module outside `graph/relate_repo.py` imports `relate`, and `ask` output for the T3 fixtures is unchanged except for the added `path:line` references.

## T15. Agent contracts, run recording, new MCP tools (added)

- `agents/contracts.py`: the six agents' input and output dataclasses with `from_dict` validation that names the failing field (R4.3). Contract round-trip tests.
- `agents/registry.py`: agent name, tool allow-list, contract names.
- MCP tools: `la_run_start`, `la_run_finish` (validate, record, mark `rejected` on a malformed payload), `la_entity_find`, `la_entity_get`, `la_callers`, `la_callees`, `la_source_excerpt` (path-confined to the source root, with a traversal test), `la_decision_add`, `la_discovery_seed`, `la_rule_candidates`.
- `runs list|show` CLI.

Done when: a malformed payload is rejected with the field path, a path outside the source root is refused, runs show parent links.

## T16. Modernization tasks, state machine, `plan` CLI (added)

- `TaskRepo.transition` enforces the status machine in design §4. Agents cannot set `approved`. `done` requires a linked succeeded Verifier run with `passed=true`. A failed task blocks its dependents.
- `la_plan_order` using `topological_order` (cycles condensed), `la_task_propose`, `la_task_list`, `la_task_get`, `la_task_update`.
- CLI `plan list|show|approve|reject`.
- Tests cover every legal and illegal transition, dependency blocking, and the verifier gate.

Done when: no code path moves a task to `approved` or `done` without the required evidence.

## T17. Orchestrator routing and `ask` evidence report (added)

- `agents/orchestrator.py` deterministic router: intent classification, identifier lookup through `find_entities`, lens candidates from the existing keyword router.
- `services/query.py` evidence builder: spans, signatures, docstrings, callers and callees with `resolution`, bounded source excerpts, business-rule candidates.
- **Partial files.** (An interim banner and per-file note already exist; this task generalises them.) An answer that lists or relies on a file with `parse_status = "partial"` says so (for example `service.py (partial: SyntaxError at line 3, symbols may be missing)`) and never states that a symbol is absent from it. Edges labelled `heuristic` are shown as such, and `unresolved` ones are not presented as calls to a known target. Test with a fixture that has a syntax error.
- `ask` output: routing, evidence with `path:start-end`, existing findings with `path:line` where known, and a paste-ready Kiro prompt naming the steering file to load (Q1 default). Records an `agent_runs` row unless `--no-save`.
- MCP `la_ask` exposes the same service.
- Not-initialised or not-analysed cases print the next command and do not raise (R6.3).

Done when: a question naming a function in the fixture returns that function's `path:start-end` and its callers with line numbers.

## T18. Steering files

- Create `archaeologist.md`, `logic-miner.md`, `spec-writer.md` (personas, Q2) plus `agent-orchestrator.md` and the five other agent files, `conventions.md`, and the generated `lens-<role_id>.md` files from design §6.
- Move steering text into `src/legacy_alchemy/resources/steering/` and make `install` copy from it. Delete the `STEERING_CONTENT` string in `install.py` (R5.6).
- `steering sync [--check]`, with the check wired into the test suite so drift fails a test.
- Front-matter on every file: `name`, `description`, `inclusion`. Lens files use `manual`.

Done when: `install` output equals the packaged files and the drift test passes. `greet` appears nowhere.

## T19. Kiro hooks

- Create the three hooks in design §6 with Kiro's hook tool (`reparse-on-save`, `tests-on-save`, `verify-reminder`). Do not hand-write the file format.
- Test what can be tested locally: the commands the hooks run exist and exit correctly.
- Report what could not be verified without running Kiro.

Done when: hook files exist under `.kiro/hooks/` and the underlying commands are tested.

## T20. README "How to contribute"

- Rewrite the stale README: current commands, project structure, and the contributor guide from design §8 (add a parser, agent, lens, steering file, migration, command, and run the pipeline locally).
- Every command in the README is run once to confirm it works as written.

Done when: a reader can follow the "add a parser" steps and see the conformance suite pick the parser up (tested with a toy parser in a scratch branch, then discarded).

## T21. Lens usage review and deletion proposal (added)

- Query `agent_runs` for lens hit counts. List lenses with zero hits and the evidence.
- **Ask the user before deleting anything.** No role is removed without confirmation (D3).
- Also review three dead queries found in T1 and left untouched: `view_files` in `agents/roles/api_designer.py`, `query_files` in `agents/roles/performance_engineer.py`, `sdk_files` in `agents/roles/platform_engineer.py`. Each computes a file list that is never used (now named with a leading `_`). Decide per lens: wire it into the finding, or delete it.

Done when: the report is delivered. Deletions happen only after the user says which.

---

## Open items carried into tasks

| Item | Where |
|---|---|
| Q6 benchmark repository (proposed: Django, pinned tag) | T12 |
| Budgets and the incremental-versus-rebuild threshold | T12, then recorded in `design.md` §4.2 |
| SQLite-side checksum cost is unmeasured | T12 |
| Hook file format and behaviour inside Kiro cannot be verified from Python | T19 |
| Windows behaviour of `os._exit` and `os.replace` is unverified | T10, T11 |
| Dropping `networkx` and `sqlite-utils` needs approval | after T14 |
