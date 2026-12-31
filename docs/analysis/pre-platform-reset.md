# Legacy Alchemy: Pre-platform-reset analysis

> Historical analysis of commit `864f5c2`. Its recommendation to move the code graph into SQLite is superseded by architecture decision A3: Relate owns code context and SQLite owns work history.

Phase 1 output. No source code was changed. Baseline measured on commit `864f5c2` using `.venv`.

## 0. The repo differs from the brief

The brief describes a small Click/Rich skeleton with `greet` and `info`. The repo is a working ~3,400-line pipeline. This changes Phase 2 from "design from scratch" to "evolve what exists", so please read this section first.

| Brief says | Repo has |
|---|---|
| Commands: `greet`, `info`, `--help`, `--version` | `init`, `info`, `analyze`, `status`, `spec {list,show,export}`, `search`, `install`, `ask`, `--version`, `--help`. **No `greet` command exists**, and `README.md` and the `greet` mention in the brief are stale. |
| `cli.py`, `__init__.py`, one test file | Also `scanner.py`, `graph.py`, `state.py`, `init.py`, `install.py`, `mcp_server.py`, and an `agents/` package (6 modules plus 17 role agents). |
| Dependencies: Click, Rich | Also `networkx`, `pathspec`, `mcp[cli]`, `sqlite-utils`, `relate-db`. |
| No `.kiro/` content mentioned | `.kiro/steering/legacy-alchemy.md` and `.kiro/settings/mcp.json` already exist (MCP server exposing 13 `la_*` tools). |

**Decision needed:** the "keep existing commands working" constraint should be read as "keep all 9 current commands working". `greet` can't be preserved because it doesn't exist. See open questions in section 6.

Baseline health:

- `pytest`: 21 passed.
- `ruff check src tests`: **245 errors** (25 auto-fixable).
- `mypy src` (strict): **35 errors in 12 files**.
- The "keep ruff and mypy clean" rule in Phase 3 is therefore not currently satisfiable without a cleanup task.

## 1. Current application flow, command by command

Project state lives in `.legacy-alchemy/` under the current working directory: `config.toml`, `state.db` (SQLite), `code.rl` (relate graph DB), `specs/*.md`. There are also `state.json` and `graph.json` files, which look like leftovers from an earlier design. Only a stale docstring in `orchestrator.py` mentions `graph.json`; no code reads or writes either file.

Every command except `init` and `install` calls `_require_init(cwd)`, which only checks that `.legacy-alchemy/` exists.

### `init [DIRECTORY]`
`init.run_init` creates `.legacy-alchemy/`, writes `config.toml` (name, description, created_at) and a default `.legacyignore`. `--force` reinitialises.

### `info`
Reads `config.toml`. If `state.db` exists, loads `MigrationState` and adds pipeline status, module count and source root.

### `analyze [SOURCE_DIR] [--force]`
`orchestrator.run_pipeline` is the only real "orchestrator". It is a fixed linear script:

1. `scanner.scan(root)`: walks the tree, applies `.legacyignore` (pathspec), maps extension to language (15 languages), hashes files. **Only Python is parsed**, using `ast`, and only for top-level function/class names and import module strings. Other languages get empty `symbols` and `imports`.
2. `CodeGraph.build(nodes)`: wipes the relate graph and rebuilds `File`, `Symbol`, `IMPORTS`, `DEFINES`.
3. `state.register_modules`: one row per file in `modules`.
4. `archaeologist.run`: keyword heuristics assign an architectural tier and write a summary string.
5. `logic_miner.run`: regex rules over path and symbol names produce "business rules" such as "Cryptographic operation".
6. `spec_writer.run`: renders one Markdown spec per file into `specs/`.

State is resumable only at pipeline level (`COMPLETED` blocks re-run unless `--force`). There is no per-stage checkpoint.

### `status`
Reads `modules` and prints a status histogram plus a per-module table.

### `spec list | show NAME | export DIR`
Operates on `specs/*.md` files directly, bypassing `state.db`.

### `search QUERY`
SQLite FTS5 over `modules.summary` via `MigrationState.search_summaries`.

### `install [WORKSPACE]`
`install.run_install` writes `.kiro/settings/mcp.json` and a steering file (`STEERING_CONTENT` embedded as a string in `install.py`) into a workspace.

### `ask QUESTION [--role] [--max-roles] [--list-roles] [--no-save]`
1. `router.route` scores the question against each role's `trigger_keywords`. `tech_lead` is always included, and the top matches fill the rest of the `--max-roles` slots.
2. Each role class (`agents/roles/*.py`) runs `analyse()`, which calls graph helpers such as `_files_touching("model")` and returns a `Finding` (files, concerns, recommendations).
3. `question._render_answer` merges findings into Markdown and, unless `--no-save`, writes it to `specs/<topic>.md`.

The answer contains file paths but **no line numbers**, and no source excerpts. The docstrings repeatedly say "when an LLM backend is wired in, replace this". Currently nothing reasons about code. Agents are keyword matchers.

### MCP server (`legacy-alchemy-mcp`)
13 tools wrap the same state/graph/pipeline code, so Kiro's model can call them. This is the one place Kiro's built-in model already enters the loop. It is consistent with the "no external LLM" constraint.

## 2. Extensibility gaps

**Adding a command.** Add a function to `cli.py` (479 lines, all commands in one file). Works, but each command repeats the same guard blocks (`_require_init`, "no DB", "no graph") and imports lazily inside the function. The README documents this but is otherwise stale.

**Adding a parser.** There is no parser interface. To support a new language today, a developer must:
- add an extension to `scanner.SUPPORTED_LANGUAGES`,
- add an `if lang == "python":` branch in `scanner.scan`,
- hardcode `kind = "function"` in `graph.build` (it cannot tell a class from a function),
- rely on `graph.build`'s import resolution, which is Python-specific (`.replace("/", ".")`, `.removesuffix(".py")`) and has a fuzzy `endswith` fallback that can link unrelated modules.

Four files change and nothing enforces a contract.

**Adding an agent.** Two different mechanisms exist, neither is a general agent contract:
- Pipeline stages (`archaeologist`, `logic_miner`, `spec_writer`) are plain modules with a `run(graph, state, ...)` function, hand-wired into `run_pipeline`. A new stage means editing the orchestrator's stage list and progress bookkeeping.
- Role agents subclass `RoleAgent`, but registration is a manual import plus list entry in `roles/registry.py`. Roles import `graph`/`state` concrete classes directly, so they cannot be tested without a built relate DB.

There is no handoff contract, no run log, no way for one agent to call another.

**Adding a steering file.** `install.py` embeds the steering text as a Python string, duplicated in `.kiro/steering/legacy-alchemy.md`. The two can drift. There are no per-agent steering files and no hooks.

**Adding a migration.** `state._migrate` is an if-chain on an integer (`current < 1`, `current < 2`) inside one function, using `sqlite_utils` calls. It works but doesn't scale beyond a few versions.

## 3. Efficiency gaps

- **Full rebuild every run.** `graph.build` begins with `MATCH (n) DETACH DELETE n`. File hashes are computed and stored but never used for incremental updates.
- **Per-row Cypher calls.** `build` issues one `execute` per file, symbol, and import. This will be slow on large codebases.
- **Symbol identity is wrong.** `Symbol` is merged on `(name, kind)` only, so every `__init__` or `main` across the repo is one node shared by all files. Queries like "who defines X" will conflate them. This is a correctness issue, not just performance.
- **Split persistence.** Two stores (SQLite for state, relate for graph) plus loose files (`specs/*.md`, `state.json`, `graph.json`). Cross-store questions (e.g. "which unmigrated files have fan-in > 5") require joining in Python. The goals call for a SQL store for modernization state. The graph is not in it.
- **Lifecycle fragility.** `MigrationState` and `CodeGraph` rely on `__del__`, manual `close()` and a "release write lock" comment in `run_pipeline`. The CLI's `ask` closes both by hand at several exit points, so any new early return risks leaking a handle. Context managers exist but are unused in the CLI.
- **`state.save()` and `graph.save()` are no-ops** kept "for API compat", yet are called after each stage. Noise that hides the real commit points.
- **Reaching into privates.** `orchestrator` calls `state._ensure_db()`, runs raw SQL, and imports `_sync_fts`. The state class does not offer a reset operation.
- **No repository layer.** `sqlite_utils` is used directly inside `MigrationState`; swapping SQL engines (a Phase 2 goal) would touch everything.
- **Code quality tooling.** 245 ruff errors and 35 mypy errors mean new regressions are invisible. Many are style (`UP`, `I`, `E501`) from wide aligned columns in `cli.py`.
- **Test coverage.** One file, 21 tests, all CLI-level end-to-end through `init`/`analyze`/`status`/`spec`. **No tests** for `search`, `ask`, `install`, `mcp_server`, `scanner`, `graph`, or any agent. `ask` is the headline feature and is untested.
- **Dependencies.** `networkx` is declared with a comment "removed when relate covers it". `relate-db` is a young dependency and a single point of failure for the graph. `.venv`-absolute path in the committed `.kiro/settings/mcp.json` will not work on another machine.
- **Repo hygiene.** `.legacy-alchemy/` (including binary `state.db` and `code.rl`) is committed. `.gitignore` does not exclude it or the generated specs. `README.md`, `pyproject.toml` author, and the "Your Name" placeholder are stale.

## 4. Missing pieces against the goals

| Goal / component | Today | Gap |
|---|---|---|
| **Parser layer** (deterministic, plugin-style) | Python `ast` snippet inside `scanner.py`; extension table for 15 languages with no parsers behind it | No `LanguageParser` interface or registry. No classes/methods/call sites/line numbers. Imports are module strings only. No calls at all, so **no call graph**. |
| **Understand flow, functions, dependencies** | File-level import graph; top-level symbol names | Function-level flow impossible: no call edges, no nested/method symbols, no signatures, no spans. |
| **Agent layer** | Heuristic pipeline stages + 17 keyword role agents | Not the suggested roles (Discovery, Explainer, Planner, Migrator, Verifier, Orchestrator). No handoff contracts, no agent-run records. Agents are not invoked via Kiro's model; they print canned text. |
| **Modernize step by step** | Nothing | No plan, no task model, no ordering by dependency, no migrator, no verifier. Only `modules.status` (pending → spec_ready), which tracks *analysis*, not *modernization*. |
| **Natural-language query** | `ask` exists | Answers come from keyword routing and heuristics. No line references, no source excerpts, no answer for "how does function X work?" (no function-level data). Not routed through Kiro's model. |
| **SQL state store** | SQLite: `modules`, `business_rules`, `pipeline`, `agent_memory`, FTS | Missing tables for projects, files-as-parsed, entities, edges, tasks, agent runs, decisions. No repository layer. Graph is in a different engine. |
| **Kiro integration** | MCP server (13 tools), one steering file, `install` | No `.kiro/specs/`, no per-agent steering, no hooks. MCP tools cover read/query but not task/plan/run recording. |
| **Developer workflow** | README for a different project | No contributor guide, no documented path to add a parser/agent/steering, no CI, no Makefile/task runner. |

### Constraint check against the current code

- *No external LLM providers:* satisfied. A grep of `src` for openai, anthropic, requests, httpx and urllib finds nothing. Nothing reasons about code yet.
- *Deterministic work lives in parsers:* **violated in spirit.** `scanner.py` parses Python inline, and `graph.build` does import resolution. Role agents re-derive facts with keyword searches over graph data.
- *Transforms not hardcoded:* satisfied (no transforms exist).
- *Existing CLI commands keep working:* satisfied today (see section 0 on `greet`).

## 5. Implications for Phase 2

These are recommendations, not decisions. I'll build on them once you confirm.

1. **Evolve, don't replace.** Keep the 9 commands and the MCP server. Add a parser layer under `src/legacy_alchemy/parsers/` and have `scanner`/`graph` consume it.
2. **Consolidate graph and state into SQL.** The brief asks for the graph to be persisted in the SQL store. That implies moving off `relate-db` (or keeping it only as an optional query index). This is the largest design decision and affects the `la_graph_cypher` MCP tool, which exposes Cypher today.
3. **Replace keyword role agents with Kiro-driven agents.** Agents become steering-file roles that call MCP tools (deterministic data in, structured results recorded back). The Python side supplies data, validation, and persistence. The reasoning is done by Kiro's model.
4. **Fix baseline hygiene first** (ruff/mypy cleanup, `.gitignore`, symbol identity bug), so Phase 3 can honestly keep tools clean.

## 6. Open questions for you

1. **`greet`:** it doesn't exist. Should I ignore it, or do you want it added for compatibility? (I'd ignore it.)
2. **Graph storage:** OK to drop `relate-db` and store the graph in SQLite tables (recursive CTEs for traversal)? That removes the Cypher MCP tool, which I'd replace with structured query tools. Alternative: keep relate as a derived read-only index.
3. **Existing role agents** (the 17 in `agents/roles/`): replace them with the six suggested agents, or keep them as an extra "specialist lens" under the Explainer? Removing them deletes code, so I need your say-so.
4. **Existing `analyze` pipeline stages** (Archaeologist, Logic Miner, Spec Writer): fold into Discovery/Explainer, or keep as-is alongside the new layer?
5. **Lint/type cleanup:** OK to make fixing the 245 ruff and 35 mypy errors the first Phase 3 task, including reformatting `cli.py`?
6. **Dependencies:** the design may add `tree-sitter` (+ language grammars) for non-Python parsers. Python-only needs nothing new (`ast`). I'll ask again before adding anything. Confirm that "start with Python" means no tree-sitter in the first iteration.
7. **Committed state:** may I add `.legacy-alchemy/` to `.gitignore` and untrack them? (Nothing deleted from disk.)
