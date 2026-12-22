# Legacy Alchemy architecture

Status: **accepted 2026-12-22**. This is the target for 1.0. Sections marked *today* describe code that exists; everything else is to be built.
Work order: [`.kiro/specs/platform-v1/tasks.md`](../.kiro/specs/platform-v1/tasks.md). Milestones: [`ROADMAP.md`](ROADMAP.md).

## 1. What it is

Legacy Alchemy turns a legacy application (COBOL, PowerBuilder, PL/SQL, VB6, ...) into a code graph, then into reviewed, language-agnostic specs, then into an approved modernization plan that coding agents carry out and verify.

It is a local CLI and MCP server. It plugs into the coding agent you already use (Kiro, Claude Code, Cursor and others). That agent's model does the reasoning. Legacy Alchemy supplies facts, enforces contracts and remembers everything.

```
legacy source ──► facts (graph) ──► module specs ──► capability specs ──► target design ──► tasks ──► new code
                  deterministic     agent + citation   agent + human        human approves    agent     verified
```

General code-graph tools stop at the graph. The difference here is the right-hand side: **a rule in the new system can be traced back to the legacy lines it came from.**

### Goals

1. Facts come from parsers, never from a model.
2. Every business rule in a spec cites source lines, and the citation is checked by code.
3. Any MCP-capable agent can drive the whole workflow.
4. Adding a language takes a catalog entry, a query file and fixtures.
5. A run can stop at any point and resume, including with a different agent.
6. A human approves specs, design and tasks. Agents cannot approve their own work.

### Non-goals for 1.0

- Calling an LLM from Python, or managing API keys.
- Fully automatic, unattended migration.
- A hosted service or web UI.
- Guaranteed equivalence. The verifier reports what evidence exists, not a proof.

## 2. Where the code stands today

| Area | Today | Consequence |
|---|---|---|
| Parsing | **Two stacks.** `parsing.py` + `resolver.py` (tree-sitter and `ast`) feed the product. `parsers/` + `graph/resolver/` (Python only, better model, conformance tests) have no product caller. | Merge first (section 5). Building on both doubles every later task. |
| Languages | Catalog lists 19 with grammars or indexing. Only COBOL and PowerBuilder ship query files; Python uses `ast`. | Others are not usable yet. `validated` in the catalog must mean "has a query and passing fixtures". |
| Legacy graph | The COBOL and PowerBuilder queries extract calls, includes and data access, but `resolver.py` reads only Python's `imports` and `calls`. The graph has **no edges** for legacy languages. | The most important functional gap. Closed by M1 tasks 5 to 9. |
| Storage | `store/` has migrations, entities, edges, tasks and runs, but the pipeline still writes through `MigrationState` and a relate graph. | Move the pipeline onto `store/` (section 6). |
| Specs | Module specs with a template, cited rules and line-range validation work through MCP. | Keep. This is the strongest part of the product. |
| Agents | One pipeline and 17 keyword-based role lenses. No contracts, handoffs or work queue. | Section 8. |
| Install | Kiro only. | Section 9. |
| Grammar setup | Grammars are built on the user's machine. COBOL's parser must also be generated, which needs Node (`npx`) and took 23 minutes and about 5.4 GB of memory on a Windows laptop. | Ship prebuilt grammars (section 5). |
| Windows | `init` crashed when the target was on another drive. Files were written in the system code page. A redirected console uses the ANSI code page, so printing `✔`-style characters raised `UnicodeEncodeError`. | Fixed (platform-v1 task 1 for files; console prints `?` for symbols it cannot encode). |
| Dependencies | `mcp[cli]>=1.0` was declared, but the server imports `mcp.server.mcpserver`, which only exists from 2.0. | Fixed (platform-v1 task 2): `>=2.0,<3`, tested on 2.0 to 2.4. |

## 3. System view

```
   Kiro        Claude Code        Cursor        other MCP hosts         terminal
     └──────────────┴───────┬───────┴──────────────┘                      │
                            │ MCP (stdio)                                 │
                   ┌────────▼─────────┐                          ┌────────▼────────┐
   interfaces      │  mcp/  tools      │                          │  cli/ commands   │
                   └────────┬─────────┘                          └────────┬────────┘
                            └───────────────────┬─────────────────────────┘
                   ┌────────────────────────────▼──────────────────────────────┐
   services        │ indexing · query · specs · planning · coordination · hosts │
                   └───┬──────────────┬───────────────┬──────────────┬─────────┘
                   ┌───▼────┐   ┌─────▼─────┐   ┌─────▼─────┐   ┌────▼─────┐
   core (pure)     │ model   │   │ resolver  │   │ contracts │   │ rules     │
                   │ (IR)    │   │           │   │           │   │ (states)  │
                   └───▲────┘   └───────────┘   └───────────┘   └──────────┘
                   ┌───┴────────────────┐       ┌──────────────────────────┐
   adapters        │ languages/ parsers │       │ store/ SQLite · cypher/   │
                   └────────────────────┘       └──────────────────────────┘
```

Dependency rules, enforced by a test:

- `interfaces → services → core`. Adapters implement protocols defined in core.
- `core` imports only the standard library. No I/O.
- CLI commands and MCP tools hold no logic. Both call the same service function, so they cannot disagree.
- Only `store/` contains SQL. Only `cypher/` imports `relate`. Nothing imports an LLM SDK or an HTTP client.

### Target package layout

```
src/legacy_alchemy/
  core/          model.py  contracts.py  states.py  ids.py  ports.py  resolver/
  languages/     catalog.toml  queries/*.scm  engine.py  grammars.py  python.py  registry.py
  store/         migrations/  repos.py  sqlite.py
  cypher/        relate_export.py
  services/      indexing.py  query.py  specs.py  planning.py  coordination.py  hosts.py
  hosts/         base.py  kiro.py  claude_code.py  cursor.py  generic.py
  resources/     agents/*.md  templates/*.md
  cli/           one module per command group
  mcp/           server.py  tools_*.py
```

## 4. Domain model (the IR)

All languages produce the same intermediate representation. It must fit a COBOL paragraph and a PowerBuilder event as naturally as a Python method.

**Nodes**

| Node | Key fields | Examples |
|---|---|---|
| `File` | path, language, sha256, parse status | `CBACT01C.cbl` |
| `Unit` | kind, name, qualified name, parent, line span | program, section, paragraph, copybook, job, step, window, control, event, class, method |
| `DataStore` | kind, name | table, file, dataset, queue, screen, DataWindow |

**Edges**

| Edge | Meaning | COBOL | PowerBuilder |
|---|---|---|---|
| `CONTAINS` | nesting | program → paragraph | window → control → event |
| `CALLS` | transfer of control | `PERFORM`, `CALL`, CICS `LINK`/`XCTL` | method call, `TriggerEvent`, `Open(w_x)` |
| `INCLUDES` | textual include | `COPY` | – |
| `IMPORTS` | module import | – | – |
| `INHERITS` | ancestor | – | `from w_sheet` |
| `ACCESSES` | data use, with `op` = read, write, update, delete | EXEC SQL, CICS `READ` | embedded SQL, DataWindow |

Every edge has `line`, `resolution` and `reason`:

- `exact`: the language's own rules decide the target.
- `heuristic`: a stated rule chose a likely target that may be wrong.
- `unresolved`: no target, or several equally good ones. The original text and candidates are kept.

A heuristic edge must never be presented as fact. Partially parsed files are flagged, and their missing symbols are "unknown", not "absent".

**Identity.** `node_id = <path>::<qualified name>`, with `#2`, `#3` for redefinitions. Names are case-folded for case-insensitive languages; the original spelling is stored. Paths are relative to the source root and always use `/`.

## 5. Indexing pipeline

```
scan ──► parse (parallel, per file) ──► resolve (whole project) ──► persist (one transaction) ──► mark specs stale
```

1. **Scan** walks the source root, applies `.legacyignore`, hashes files, and detects language by extension, then by content for shared extensions.
2. **Parse** is a pure function `(path, text) → ParsedFile`. It never raises on bad input; it returns diagnostics. Unchanged hashes are skipped.
3. **Resolve** is pure. A generic resolver handles names and scopes. Languages with their own binding rules supply a strategy: Python has one today, COBOL needs `COPY` and dynamic `CALL`, PowerBuilder needs ancestor lookup.
4. **Persist** replaces the affected rows in one SQLite transaction. A crash leaves the old index or the new one, never a mixture.
5. **Stale marking** flags specs whose source, or whose direct dependencies' specs, changed.

### Merging the two stacks

| Keep from the older stack | Keep from the newer stack |
|---|---|
| Declarative `.scm` queries and `catalog.toml` | Frozen dataclasses, line spans, diagnostics |
| Grammar build and cache | Registry with entry points |
| Data access, includes, call scope | Resolution labels and reason codes |
| COBOL and PowerBuilder support | Conformance suite and mutation checks |

`core/model.py` becomes the only model. A single `QueryDrivenParser` serves every tree-sitter language. The Python `ast` parser stays, since it is more precise. Then `parsing.py`, `resolver.py` and `graph/legacy.py` are deleted.

As built (tasks 5 and 6): the engine is `parsers/query_driven.py`, and `parsers/languages/catalog_languages.py` registers one parser per catalog language that has a query file. They move to `languages/` with task 12. Each file gets a `module` unit whose qualified name is its path. A capture `@variable` on the name node marks a target written as a data name (`CALL WS-PGM`). The grammar and query load when the parser is created, so `parse_file` reads only its arguments. Differences from `parsing.py`, each with its reason, are in `docs/analysis/parser-comparison.md`.

As built (task 7): `graph/resolver/strategy.py` defines `ResolverStrategy`; `python.py` (T5 rules, unchanged), `cobol.py` and `powerbuilder.py` implement it, and each module's docstring lists its rules and reason codes. COBOL writes to a data item (MOVE, INITIALIZE, ACCEPT, READ INTO, STRING, UNSTRING, SET, COMPUTE, CALL USING) are `ValueBinding`s with `initial: false`, so `CALL WS-PGM` resolves only when WS-PGM has one VALUE and none of these touch it. Even then the edge is `heuristic`: a write to a group item that contains WS-PGM is not seen, because the model has no data hierarchy yet. Recording level numbers would allow `exact` for 01/77 items that nothing redefines. Copybooks are listed as `copybook` files from the catalog, so `COPY` can resolve. The store accepts `INCLUDES` edges from migration 0004 (task 8).

### Adding a language

1. Catalog entry: extensions, grammar repository pinned to a commit, licence, case sensitivity.
2. `queries/<language>.scm` using the documented capture names.
3. Fixtures with `expected.json`. The conformance suite picks them up.
4. Optional resolver strategy.

External packages can register through the `legacy_alchemy.parsers` entry point. **Grammar distribution.** Users should never compile a grammar. CI builds the pinned commits for each platform and publishes them as wheels, for example `legacy-alchemy-grammars-cobol`, installed with `pip install legacy-alchemy[cobol]`. Local builds stay available for contributors and unlisted platforms. Each wheel includes the grammar's licence.

Maturity is measured, not declared:

| Level | Requirement |
|---|---|
| `experimental` | grammar builds, one fixture passes |
| `beta` | units, calls and data access covered by fixtures |
| `validated` | also measured on an open-source application, with precision and recall published |

Preprocessing (COBOL `COPY REPLACING`, fixed-format columns) keeps a line map, so citations always point at the original file.

## 6. Storage

**Decision (A3): SQLite is the only source of truth, and all product reads use it.** The relate database becomes an optional export used only by `la_graph_cypher`.

The earlier design (D2, tasks T7 to T13) answered questions from relate and therefore needed a write-ahead protocol, drift detection, checksums, crash recovery and refusal logic between two databases. `store/` already holds entities and edges. Callers, callees, impact and shortest path are indexed lookups or recursive queries in SQLite. With one read path that machinery is unnecessary: if the export's generation is behind, rebuild it.

As built (task 8, migration 0004): `entities.kind` is open (only `''` is refused) and has a `spelling` column; `data_stores` holds one row per (kind, schema, name) a project uses; `edges` accept `INCLUDES` and `ACCESSES`. An `ACCESSES` edge points at a data store and carries `op`; CHECK constraints keep store targets and `op` to `ACCESSES` only. `edges.replace_all` replaces the project's data stores with its edges, so no store is left that nothing uses.

As built (task 9): `services/indexing.py` `index_project(store, root)`. Migration 0005 adds `source_files.facts_json`, the cached `ParsedFile` of each file; a file is parsed again only when its hash or parser version changes, and a result from a parser whose grammar is not built is never cached. Resolution always covers the whole project. All writes happen in one transaction, committed last; tests kill the process just before and just after the commit. `ACCESSES` edges come from `graph/resolver/data.py`, which shares the variable rule (`strategy.variable_value`) with COBOL `CALL`. Deviation: the specs tables planned as migration 0005 (task 21) become 0006. Not persisted yet: Python module dependencies (no repository for `dependencies`). The CLI and MCP still use the old pipeline until task 10.

Main tables: `source_files`, `entities`, `edges`, `dependencies` *(today)*; `data_stores`, `specs`, `spec_rules`, `rule_citations`, `capabilities`, `reviews`, `work_items`, `events` *(new)*; `mod_tasks`, `task_deps`, `agent_runs`, `decisions` *(today, unused)*.

What goes where in the user's project:

```
.legacy-alchemy/
  config.toml     commit    source root, languages, budgets
  specs/          commit    reviewed Markdown: the product's output
  state.db        ignore    rebuildable index, plus coordination state
  graph.rl        ignore    optional Cypher export
```

Specs are committed so that teams can review them in pull requests. The database keeps parsed copies and `specs import` restores them on a fresh clone. Approvals are stored in the spec's front matter for the same reason. Coordination state is local in 1.0.

## 7. Specs

| Level | Artifact | Written by | Gate |
|---|---|---|---|
| L0 | Facts: units, edges, data access | parsers | conformance tests |
| L1 | **Module spec**: purpose, rules, inputs and outputs, data, errors *(today)* | Analyst agent | schema and citation validation, then Reviewer |
| L2 | **Capability spec**: "Interest calculation", spanning modules | Domain agent | every L1 rule assigned or explicitly excluded; human approval |
| L3 | **Target design**: architecture, stack, data model, interfaces | Architect agent | human approval |
| L4 | **Task plan**: ordered tasks with scope and acceptance checks | Planner agent | human approval per task |

L1 and L2 are language-agnostic. The target language first appears in L3, so one set of specs can serve several targets.

Rules are data, not only prose:

```markdown
### BR-CBACT04C-003: Default interest group
When no rate exists for the account's group, the rate of group `DEFAULT` applies.
- Source: CBACT04C.cbl L415-L440
- Confidence: high
```

Validation in code rejects a spec if a section is missing, a rule has no citation, a citation is outside the file, or the source hash changed since the context was issued. Code cannot tell whether the cited lines support the rule. That is the Reviewer agent's job, and it works from the source without seeing the Analyst's reasoning.

**Traceability.** `legacy line → rule → capability → task → new file → test`. `legacy-alchemy trace BR-CBACT04C-003` prints the chain and `coverage` lists units with no spec, rules with no capability and rules with no test.

**Export.** `spec export --format kiro` writes capability specs as `.kiro/specs/<name>/{requirements,design,tasks}.md`. `--format markdown` serves other tools.

## 8. Agents and coordination

### What an agent is here

An agent is a **prompt file, an allowed tool list, and an input and output contract**. The host runs it. Legacy Alchemy never starts a model.

| Agent | Input | Output | May not |
|---|---|---|---|
| Orchestrator | user goal, project status | next work items | write specs or code |
| Analyst | one module's context | L1 spec | review its own spec |
| Reviewer | spec and source | accept, or findings | edit the spec |
| Domain | accepted L1 specs | L2 capabilities | add rules without a citation |
| Architect | L2 specs, user constraints | L3 design | approve it |
| Planner | L2, L3, graph order | L4 tasks (`proposed`) | approve them |
| Migrator | one `approved` task | code in the declared scope | touch other files |
| Verifier | task and diff | evidence and verdict | change code |

The 17 existing roles (security, database, SRE and so on) remain as **lenses**: checklists attached to an Analyst, Reviewer or Architect run. They are not separate agents.

### How agents communicate

Agents do not message each other directly, because hosts differ in what they support. They coordinate through a **shared work queue** in SQLite:

```
la_work_claim(agent, kinds)      → work item + input + lease   (or: nothing ready)
la_work_heartbeat(item, lease)   → extends the lease
la_work_submit(item, lease, out) → validated; unlocks dependent items, or returns field errors
la_work_release(item, reason)    → back to the queue
```

- **Hosts with subagents** run several workers that claim different items. **Hosts without them** use the same loop in one session. The protocol is identical.
- Claims are atomic. An expired lease returns the item to the queue, and a late submission with the old lease is rejected.
- Items form a dependency graph. Module specs are ordered with dependencies first; call cycles are grouped into one item.
- After three failed submissions or two rejected reviews, an item becomes `needs_human`. There are no endless agent loops.
- Handoffs are structured outputs plus `decisions`: short notes with citations that later agents receive in their context.
- `events` is an append-only log of every claim, submission and approval. `runs show` prints it.

### State machines

```
spec:  missing → draft → in_review → accepted → approved       source changed: any → stale
                   ▲         │
                   └─ findings┘

task:  proposed → approved → in_progress → verifying → done
                     ▲                         │
                     └──────── failed ◄────────┘
```

Approval is a CLI command (`legacy-alchemy approve ...`) and is not exposed as an MCP tool. This prevents accidental self-approval. It is not a security boundary, because an agent with shell access could run the command; the prompts forbid it and the event log shows it.

### Verification

The Verifier records the strongest level it achieved and never implies a stronger one:

| Level | Evidence |
|---|---|
| V1 | builds, passes lint, diff stays in scope |
| V2 | tests derived from each cited rule pass |
| V3 | recorded legacy inputs and outputs match |
| V4 | legacy and new programs run side by side on the same data |

V3 and V4 need data or a runtime that users must supply (for COBOL, possibly GnuCOBOL).

## 9. Interfaces

### CLI

| Command | Purpose |
|---|---|
| `init [--source DIR] [--host NAME]...` | create the project, detect languages, offer to connect detected hosts |
| `install <host> [--global] [--dry-run]`, `uninstall <host>` | connect or disconnect a coding agent |
| `analyze [--changed]`, `status`, `doctor` | index, progress, diagnosis |
| `ask`, `search`, `graph callers/callees/impact/path` | query |
| `spec list/show/export/import`, `coverage`, `trace` | specs |
| `review`, `approve`, `reject` | human gates |
| `plan show`, `runs list/show` | plan and history |
| `languages list/build` | parser packs |

Existing commands keep working. `install WORKSPACE_DIR` and `grammars` remain as deprecated aliases for one minor release. Read commands accept `--json`.

### Host adapters

```python
class HostAdapter(Protocol):
    name: str
    def detect(self, workspace: Path) -> bool: ...
    def plan(self, workspace: Path, scope: Scope) -> list[FileChange]: ...
```

Adapters only **describe** changes. One shared writer applies them: merge JSON, back up the file, never discard a file it cannot parse, support `--dry-run`, and record what it wrote so that `uninstall` removes only that.

| Host | MCP configuration | Instructions | Format checked |
|---|---|---|---|
| Kiro | `.kiro/settings/mcp.json` | `.kiro/steering/*.md` | yes |
| Claude Code | `.mcp.json` | skill or `CLAUDE.md` section | MCP path only |
| VS Code Copilot | `.mcp.json` | `AGENTS.md` | MCP path only |
| Cursor, Codex | to confirm against current docs | to confirm | **no** |
| Generic | printed snippet | `AGENTS.md` section | – |

Prompts are written once in `resources/agents/` and rendered per host. Configuration refers to a command on `PATH` or `uvx`, never to an absolute virtual-environment path, so it can be committed. Deviation (task 4): `install --absolute-path` opts in to this environment's absolute server path, for users who cannot put `legacy-alchemy-mcp` on `PATH`; `install` warns when the command is not on `PATH`.

### MCP tools

The existing `la_` tools remain. New groups: `la_work_*`, `la_graph_callers|callees|impact`, `la_rule_*`, `la_plan_*`, `la_trace`. Conventions:

- Structured output with `generation`, `truncated` and `next_cursor`.
- Default response budget of about 8,000 tokens. Large results are paged.
- Errors state the cause and the next call to make.
- Tools are marked read-only or not, so hosts can auto-approve safe ones.
- The project directory is optional when the server was started for one project.

## 10. Quality attributes

**Security and privacy**
- No telemetry and no network calls, except `languages build`, which fetches grammars at pinned commits (and, for some, the tree-sitter CLI through `npx`). Source leaves the machine only through the user's own agent.
- Legacy source is untrusted input. A comment may contain instructions aimed at a model, so excerpts are delimited as data and prompts say to ignore instructions in them. This reduces the risk; human gates are the backstop.
- Paths are confined to the source root after resolving symlinks. Cypher is read-only.
- Grammars are native code running in-process. Release builds use reviewed, pinned commits with recorded checksums.
- Likely secrets in source are masked in tool output by default.

**Scale.** The design target is one million lines on a laptop. Parsing uses a process pool, indexing is incremental, and queries are paged. Performance budgets are set from a benchmark, not guessed.

**Accuracy.** Each validated language has a hand-labelled sample. CI reports edge precision and recall, and a drop fails the build. Published figures always name the corpus and commit.

**Compatibility.** Python 3.11+, on Linux, macOS and Windows. All file access states UTF-8 explicitly; legacy source is decoded by detection, with EBCDIC configured explicitly.

**Testing.** Unit tests for core, conformance per language, contract tests per tool and host adapter, snapshots of the CLI and MCP surface, crash and concurrency tests for the queue, and one end-to-end scenario with a scripted agent so that CI needs no model.

## 11. Decisions

| # | Decision | Reason | Cost |
|---|---|---|---|
| A1 | The host's model does all reasoning | no keys, works with any agent, private | quality varies by host; validation must be strict |
| A2 | One IR and one parser engine | the two stacks already diverge | an up-front merge with no visible feature |
| A3 | SQLite is the source of truth, relate is an export. **Replaces D2** | removes cross-database consistency work | path queries need care to stay fast |
| A4 | Work queue instead of agent messaging | works across hosts, resumable, auditable | agents poll |
| A5 | Rules are structured records with ids | traceability and coverage | stricter spec format; existing specs need conversion |
| A6 | Human approval through the CLI only | clear accountability | an extra step |
| A7 | Host adapters return a change plan | safe, testable, reversible | a small abstraction |
| A8 | COBOL first, then PowerBuilder | COBOL has public sample applications to measure against | other languages wait |

## 12. Main risks

| Risk | Response |
|---|---|
| Plausible but wrong specs | citations, independent Reviewer, human approval, visible confidence |
| Grammar gaps on real dialects | partial-parse reporting, measured recall, fixtures contributed by users |
| Scope is large for one maintainer | one language end to end before widening; see roadmap |
| Host configuration formats change | small adapters, contract tests, `doctor` |
| `relate-db` stalls | it is optional after A3 |
