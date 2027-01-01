# Legacy Alchemy architecture

Status: **revised 2026-12-31** (Relate code graph, SQLite work history; decisions A3 and A10 to A19). This is the target for 1.0. Sections marked *today* or "As built" describe code that exists; everything else is to be built.
Work order: [`docs/kiro/README.md`](kiro/README.md). Milestones: [`ROADMAP.md`](ROADMAP.md).

## 1. What it is

Legacy Alchemy turns a legacy application (COBOL, PowerBuilder, PL/SQL, VB6, ...) into a code graph, then into reviewed, language-agnostic specs, then into an approved modernization plan that coding agents carry out and verify.

You start it by typing `legacy-alchemy`. That opens an interactive session in the terminal, like Claude Code: you ask about the legacy system, start work, watch the agents, and approve results in one place. Behind the session, a LangGraph workflow runs the coding agents you already use (Claude Code first, then Kiro, Codex and others). Their models do the reasoning. **Legacy Alchemy decides who works on what, with which facts, within which budget, and what counts as finished.** The user can always see the current stage, the cost so far, the expected cost and the effect of a change, and approves each stage.

```
legacy source ──► facts (graph) ──► module specs ──► capability specs ──► target design ──► tasks ──► new code
                  deterministic     agent + citation   agent + human        human approves    agent     verified
```

Others lead from legacy code to new code as well: Anthropic's modernization plugin, Microsoft's open-source agents, AWS Transform. The difference here is what can be shown about a spec, by code and not by a model: **which lines each rule comes from, which code no rule mentions, and whether the source has changed since.** Any coding agent can use that through MCP, whoever writes the spec.

### What counts as legacy

A language belongs here when **business applications still run on it, few people can still maintain it, and the owners want to move off it.** Python, Java and C#/.NET do not qualify. They are what we migrate *to*, never what we parse.

| Tier | Languages | Why, and what stands in the way |
|---|---|---|
| **1. Now** | COBOL with copybooks, embedded SQL and CICS, and **JCL**; PowerBuilder with DataWindow | The largest legacy base, and one that few open tools serve. JCL says which programs run, in what order, on which files, so a mainframe system cannot be understood without it. |
| **2. Next** | PL/SQL, VB6 | Contributor pull requests #43 and #44 exist. |
| **3. When the grammar allows** | RPG with CL and DDS (IBM i), PL/I | RPG is wanted: 88% of the shops in Fortra's 2026 IBM i survey use it. But the only open grammar we found leaves 18.6% of lines in error, so the work starts there. |
| **Welcome as contributions** | Delphi, Progress ABL, ABAP, HLASM, Fortran, Ada, ColdFusion | Not in the catalog until someone brings a query and fixtures. |

A language is listed in the product only when it works. A tier 3 language is not started while a tier 1 language is unfinished.

### Goals

1. Facts come from parsers, never from a model.
2. Every business rule in a spec cites source lines, and the citation is checked by code.
3. The user is in control: stage, cost and impact are visible before and during the work (section 9).
4. Several agents work in parallel, and any supported agent can be used.
5. Existing, tested tools are used wherever they fit (section 12).
6. Adding a language takes one folder: settings, a query file and fixtures.
7. A run can stop at any point and resume, including with a different agent.
8. A human approves specs, design and tasks. Agents cannot approve their own work.

### Non-goals for 1.0

- Calling an LLM from Python, or managing API keys.
- Fully automatic, unattended migration.
- A hosted service or web UI.
- Guaranteed equivalence. The verifier reports what evidence exists, not a proof.

## 2. Where the code stands today

Checked against `main` at tag `pre-architecture-reset` (2026-12-24).

| Area | Today | Consequence |
|---|---|---|
| Facts | One model and one parser engine; parsers and resolvers write the complete legacy-code graph directly to Relate. | **Keep.** Relate is the source of truth for code context (A3). |
| Python as a source language | Its own parser, resolver and import rules: about 1,200 lines. Much of the test suite uses Python files as samples, partly because CI can parse nothing else. | Remove (A15). |
| Catalog | 19 languages listed, 2 usable. | List only what works or is being worked on (section 1). |
| Graph | Relate answers every product graph read and Cypher query. SQLite stores workflow history and records which Relate generation each agent used. | Keep (A3). A missing or damaged Relate graph requires deterministic reindexing from source. |
| Multi-agent | LangGraph runs Analyst and Reviewer agents in parallel, with resume and approval (`workflow/run.py`, `workflow/stages/specs.py`). | Works, but hard to notice: it is reached only through `run`, and shows nothing until it ends. |
| Specs | **Two systems that do not share data.** `run` saves reviewed specs in the `specs` tables. `analyze`, `status`, `spec list` and the `la_spec_*` tools use the older `agents/` pipeline: Markdown files and the `modules` table. | After a successful `run`, `spec list` prints "No specs generated yet". Remove the older one first (section 7). |
| "Agents" without a model | `agents/orchestrator.py` and `agents/archaeologist.py` are plain Python steps named after agents. `ask` prints checklists and calls no agent. | Remove. An agent is something a model runs (section 8). |
| Interface | 14 one-shot commands. No session, no conversation. | Section 10. |
| After specs | Capabilities, design, planning, migration and verification do not exist. | The product cannot modernize anything yet. |
| Grammars | Built on the user's machine; COBOL takes over 20 minutes. CI does not build them, so it skips the COBOL and PowerBuilder parsing tests. | Section 5. |

## 3. System view

```
        you                                   coding agents you already use
         │                                    (Claude Code, Kiro, Codex)
┌────────▼─────────┐  ┌──────────────┐               ▲            │
│ tui/  the session│  │ cli/ scripts │               │ start      │ la_ tools
│ (Textual)        │  │ and CI       │               │            ▼
└────────┬─────────┘  └──────┬───────┘               │     ┌──────────────┐
         └─────────┬─────────┘                       │     │ mcp_server   │
          ┌────────▼──────────┐                      │     └──────┬───────┘
          │ session/  engine  │  commands in,        │            │
          │                   │  events out          │            │
          └───┬───────────┬───┘                      │            │
     question │           │ work                     │            │
        ┌─────▼────┐ ┌────▼──────────────────┐       │            │
        │ Guide    │ │ workflow/  LangGraph  │       │            │
        │ (chat)   │ │ stages and gates      │       │            │
        └─────┬────┘ └────┬──────────────────┘       │            │
              └─────┬─────┘                          │            │
              ┌─────▼──────────────┐                 │            │
              │ workflow/runners   ├─────────────────┘            │
              └────────────────────┘                              │
┌─────────────────────────────────────────────────────────────────▼──────┐
│ services/   indexing · query · specs · estimate                         │
├─────────────────────────────────────────────────────────────────────────┤
│ core/model · parsers · graph/resolver · contracts · adapters            │
├───────────────────────────────┬─────────────────────────────────────────┤
│ cypher/  Relate code graph    │ store/  SQLite workflow history         │
└───────────────────────────────┴─────────────────────────────────────────┘
```

The four parts to remember:

1. **Facts.** Parsers turn code into units and relationships in Relate. No model is involved.
2. **History.** SQLite records questions, runs, decisions, approvals, costs and work status, linked to the Relate generation used.
3. **Workflow.** LangGraph gives modules to agents, checks their output and stops at gates.
4. **Session engine.** Takes commands, emits events. It knows nothing about the screen.
5. **Screens.** The terminal UI, the scripted commands and the MCP server. They hold no logic.

### A small kernel with plug-ins

This is a **microkernel architecture**: a small core that rarely changes, and plug-ins around it that can be added, replaced or removed without touching the core. A phone works the same way: the system stays, apps come and go.

```
      languages               agents                 stages              lenses
  COBOL · PowerBuilder   Kiro · Claude Code     specs · capabilities   security · database
  PL/SQL · VB6 · JCL     Codex · Gemini         design · plan · migrate     ...
          │                    │                      │                    │
══════════▼════════════════════▼══════════════════════▼════════════════════▼═══════
   KERNEL   code model · index and graph · store · workflow engine · session
═══════════════════════════════════▲═══════════════════════════════════════════════
                                   │ commands in, events out
                       terminal · scripts · MCP server
```

| Plug-in | To add one | What it must provide | From outside this repository |
|---|---|---|---|
| Language | one folder `languages/<id>/` | `language.toml`, `query.scm`, and `resolver.py` only if the language has its own binding rules | yes, entry point `legacy_alchemy.languages` |
| Agent | one entry in `agents.toml` | the command that starts it in ACP mode | yes, in the user's `config.toml` |
| Lens | one Markdown file | title, keywords, checklist | yes, a file in the project |
| Stage | one module in `workflow/stages/` | items, contracts, checks, gate | no, not before 1.0 |

As built (2026-12-25): languages are plug-ins as described. Agents are so only for `install`: the workflow always starts Claude Code, until prompts 07 and 13. The lens files are not read by any code until 07. `specs` is the only stage.

Rules:

- **The kernel never names a plug-in.** No `if language == "cobol"` outside `languages/cobol/`. A test searches for this.
- **A plug-in imports the kernel's public types, never another plug-in.**
- **A broken plug-in does not break the program.** It is skipped, and the session says which one and why.
- Python's own entry points find outside plug-ins (`importlib.metadata`). We write no plug-in framework.
- These four are the only plug-in kinds. A new kind needs two real examples first.
- A language or agent plug-in from outside is code that runs on the user's machine. Installing a package is the user's consent; a project folder can never load one by itself.

**Design principles, in the form we use them.** One reason to change per module (S). New languages and agents are added, not edited in (O). Every plug-in of a kind passes the same contract tests, so they are interchangeable (L). Plug-in interfaces have one or two methods (I). The kernel defines the interfaces and the plug-ins depend on them (D). A pattern is used when it removes code or a dependency, never for its name.

Dependency rules, enforced by a test:

- `interfaces (tui, cli, mcp_server) → session → workflow → services → adapters → core`. The MCP server may skip `session` and call `services`.
- `core` imports only the standard library. No I/O.
- `contracts/` holds each agent's input and output models, written with Pydantic (section 12). It sits beside the adapters: it may import `core`, and `core` never imports it. Decided in task 15; earlier versions of this document put `contracts.py` in `core`, which the standard-library rule does not allow.
- Screens, commands and MCP tools hold no logic. They call the same functions, so they cannot disagree.
- Only `store/` contains SQL. Only `cypher/` imports `relate`. Only `workflow/` imports `langgraph`. Only `tui/` imports `textual`. Our code imports no LLM SDK or HTTP client.
- One owner per fact. Parsed code facts live in Relate. Specs, decisions, reviews, runs and costs live in SQLite. Markdown is output and is never read back as truth.

### Target package layout

Existing packages keep their names; renaming them is work without a benefit.

```
src/legacy_alchemy/
  core/  contracts/  parsers/  languages/  graph/  store/  cypher/     as today, except languages/
  services/      indexing.py  query.py  specs.py  coverage.py  estimate.py
  workflow/      stages/ (specs, then capabilities, design, plan, migrate)
                 runners/ (claude, acp, fake)  events.py  context.py  lock.py
  session/       engine.py  commands.py  events.py  guide.py
  tui/           app.py  prompt.py  blocks.py  theme.py  session.tcss
  resources/     agents/*.md  agents/lenses/*.md
  cli.py  mcp_server.py  init.py  install.py

plug-in folder:  languages/cobol/     language.toml  query.scm  resolver.py
                 languages/plsql/     language.toml  query.scm
                 (as built, prompt 02c; a language's fixtures/ are in the folder too)

removed:         agents/orchestrator.py  agents/archaeologist.py  agents/spec_writer.py
                 agents/lenses.py (the Markdown lenses stay)  store/progress.py
```

## 4. Domain model (the IR)

All languages produce the same intermediate representation. It must fit a COBOL paragraph and a PowerBuilder event as naturally as a JCL step.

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
| `ACCESSES` | data use, with `op` = read, write, update, delete | `READ`, `REWRITE`, EXEC SQL, CICS `READ` | embedded SQL, DataWindow |

Every edge has `line`, `resolution` and `reason`:

- `exact`: the language's own rules decide the target.
- `heuristic`: a stated rule chose a likely target that may be wrong.
- `unresolved`: no target, or several equally good ones. The original text and candidates are kept.

A heuristic edge must never be presented as fact. Partially parsed files are flagged, and their missing symbols are "unknown", not "absent".

**Identity.** `node_id = <path>::<qualified name>`, with `#2`, `#3` for redefinitions. Names are case-folded for case-insensitive languages; the original spelling is stored. Paths are relative to the source root and always use `/`.

## 5. Indexing pipeline

```
scan ──► parse (parallel, per file) ──► resolve (whole project) ──► build Relate ──► atomic replace
```

1. **Scan** walks the source root, applies `.legacyignore`, hashes files, and detects language by extension, then by content for shared extensions.
2. **Parse** is a pure function `(path, text) → ParsedFile`. It never raises on bad input; it returns diagnostics. Unchanged hashes are skipped.
3. **Resolve** is pure. A generic resolver handles names and scopes. Languages with their own binding rules supply a strategy: COBOL needs `COPY` and dynamic `CALL`, PowerBuilder needs ancestor lookup.
4. **Persist** writes the complete next graph and parse cache to a temporary Relate file, commits it, then atomically replaces `code.rl`. A crash leaves the old complete generation or the new one.
5. **History linkage** records the immutable Relate generation on every agent run and spec in SQLite. Source hashes still decide when a spec is stale.

### Merging the two stacks

| Keep from the older stack | Keep from the newer stack |
|---|---|
| Declarative `.scm` queries and `catalog.toml` | Frozen dataclasses, line spans, diagnostics |
| Grammar build and cache | Registry with entry points |
| Data access, includes, call scope | Resolution labels and reason codes |
| COBOL and PowerBuilder support | Conformance suite and mutation checks |

`core/model.py` becomes the only model. A single `QueryDrivenParser` serves every tree-sitter language. Then `parsing.py`, `resolver.py` and `graph/legacy.py` are deleted.

As built (tasks 5 and 6): the engine is `parsers/query_driven.py`, and `parsers/languages/catalog_languages.py` registers one parser per catalog language that has a query file. They move to `languages/` with task 12. Each file gets a `module` unit whose qualified name is its path. A capture `@variable` on the name node marks a target written as a data name (`CALL WS-PGM`). The grammar and query load when the parser is created, so `parse_file` reads only its arguments. Differences from `parsing.py`, each with its reason, are in `docs/analysis/parser-comparison.md`.

As built (task 7): `graph/resolver/strategy.py` defines `ResolverStrategy`; `python.py` (T5 rules, unchanged), `cobol.py` and `powerbuilder.py` implement it, and each module's docstring lists its rules and reason codes. COBOL writes to a data item (MOVE, INITIALIZE, ACCEPT, READ INTO, STRING, UNSTRING, SET, COMPUTE, CALL USING) are `ValueBinding`s with `initial: false`, so `CALL WS-PGM` resolves only when WS-PGM has one VALUE and none of these touch it. Even then the edge is `heuristic`: a write to a group item that contains WS-PGM is not seen, because the model has no data hierarchy yet. Recording level numbers would allow `exact` for 01/77 items that nothing redefines. Copybooks are listed as `copybook` files from the catalog, so `COPY` can resolve. Relate stores `INCLUDES` as first-class relationships.

### Adding a language

As built (prompt 02c): a language is one folder, `languages/<id>/` or in another package.

1. `language.toml`: label, extensions, case sensitivity, status, and the grammar repository pinned to a commit with its licence.
2. `query.scm` using the documented capture names.
3. `fixtures/` with `expected.json`. The contract suite picks them up.
4. Optional `resolver.py` with a class `Resolver`.

`legacy_alchemy.languages.find_languages()` finds them all; other packages add folders through the `legacy_alchemy.languages` entry point group. A folder that cannot be read is skipped with its reason, and the others still work. A parser's version includes a hash of its `language.toml` and `query.scm`, so changing either parses the files again. **Grammar distribution.** Users should never compile a grammar. CI builds the pinned commits for each platform and publishes them as wheels, for example `legacy-alchemy-grammars-cobol`, installed with `pip install legacy-alchemy[cobol]`. Local builds stay available for contributors and unlisted platforms. Each wheel includes the grammar's licence.

Maturity is measured, not declared:

| Level | Requirement |
|---|---|
| `experimental` | grammar builds, one fixture passes |
| `beta` | units, calls and data access covered by fixtures |
| `validated` | also measured on an open-source application, with precision and recall published |

Preprocessing (COBOL `COPY REPLACING`, fixed-format columns) keeps a line map, so citations always point at the original file.

## 6. Storage

**Decision (A3, corrected 2026-12-31): Relate is the source of truth for legacy-code context. SQLite is the source of truth for work history.** They have different jobs and no parsed code fact has two writable owners.

| Information | Owner | Examples |
|---|---|---|
| Legacy-code knowledge | Relate (`code.rl`) | files, units, containment, calls, includes, inheritance, data access, datasets, parse diagnostics and cached parser output |
| Work history | SQLite (`state.db`) | projects, questions, agent runs, decisions, tasks, specs, reviews, approvals, costs and pending/completed status |
| Source and deliverables | Git/filesystem | original legacy source, modernized source, tests and reviewed Markdown specs |
| Workflow continuation | SQLite checkpointer (`workflow.db`) | LangGraph checkpoints and call limits |

`cypher/relate_graph.py` is the only adapter that imports `relate`. It writes `File`, `Entity`, `Symbol` and `DataStore` nodes. Resolver edges with known targets are first-class `DEFINES`, `CALLS`, `INCLUDES`, `INHERITS`, `IMPORTS` and `ACCESSES` relationships with source line, resolution and reason. Unresolved references are compact metadata on their source entity because they are not real graph connections. `File`, `Symbol` and their documented properties remain available to `la_graph_cypher`; nested containment uses entity-to-entity `DEFINES`, and every symbol carries its file path. Structured product questions and arbitrary read-only Cypher use this same graph.

`services/indexing.py` reads unchanged `ParsedFile` values from Relate, resolves the complete project and writes the next complete graph to a temporary `.rl` file. Relate commits that file before an atomic rename replaces `code.rl`. Tests terminate the process before and after the rename: the visible graph is always one complete generation. A missing or damaged graph is never reconstructed from SQLite; reads fail closed and `index` deterministically rebuilds it from source.

SQLite schema 9 adds `graph_generation` to `agent_runs` and `specs`. Every agent result therefore names the immutable Relate generation that supplied its context. Source and context-file hashes still provide fine-grained staleness checks. The same migration removes the obsolete SQLite graph tables after backing up the pre-migration database; product code contains no SQLite graph repository.

This split avoids a distributed write protocol. Indexing commits project identity in SQLite first, then atomically replaces the independently rebuildable Relate graph. Workflow operations write SQLite and only read an immutable Relate generation. No operation tries to commit the same fact to both databases.

What goes where in the user's project:

```
.legacy-alchemy/
  config.toml     commit    source root, languages and budgets
  specs/          commit    reviewed Markdown output
  code.rl         ignore    canonical, rebuildable legacy-code graph
  state.db        ignore    durable workflow and modernization history
  workflow.db     ignore    LangGraph checkpoints and call limits
```

Specs are committed so teams can review them in pull requests. SQLite remains the structured record of attempts, reviews and approvals. Coordination state is local in 1.0.

## 7. Specs

**One spec system (A12).** The tables written by the workflow (`specs`, `spec_rules`, `rule_citations`, `reviews`) are the only record of a spec. `services/specs.py` reads them for every screen and writes the Markdown file when a spec is approved. The older `agents/spec_writer.py` and `store/progress.py` are deleted. An editor agent that writes a spec through MCP uses the same contract and tables, and its spec is reviewed like any other.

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

An agent is a **prompt file, an allowed tool list, and an input and output contract**. A coding agent's command-line program runs it, using the user's own subscription or key.

| Agent | Input | Output | May not |
|---|---|---|---|
| Guide | the user's message, read-only `la_` tools | an answer with citations, or a proposed command | start work, approve, or edit files |
| Analyst | one module's context | L1 spec | review its own spec |
| Reviewer | spec and source | accept, or findings | edit the spec |
| Domain | accepted L1 specs | L2 capabilities | add rules without a citation |
| Architect | L2 specs, user constraints | L3 design | approve it |
| Planner | L2, L3, graph order | L4 tasks (`proposed`) | approve them |
| Migrator | one `approved` task | code in the declared scope | touch other files |
| Verifier | task and diff | evidence and verdict | change code |

The 17 existing roles (security, database, SRE and so on) become **lenses**: short checklists added to an Analyst, Reviewer or Architect prompt. Their keyword-matching Python (about 2,000 lines) is removed.

As built (task 14): the lenses are `resources/agents/lenses/<id>.md`, one per former role and with its id. TOML front matter holds the label, description, routing keywords and the graph facts to compute (files whose symbols contain a term, files whose path or symbols match a pattern, files by language, hub, isolated, untested, largest and undocumented files, business rules); the body holds the checks (one per concern the role raised) and its recommendations. `agents/lenses.py` loads and validates them with Pydantic, routes a question by keyword as before, computes the facts from the index, and renders them with the checklist. `ask`, `ask --role` and `ask --list-roles` work as before and call no model. `agents/roles/`, `agents/router.py` and `agents/question.py` are deleted (2,391 lines).

There is no "Orchestrator" agent. Deciding which module comes next is graph order, retries and limits: code does that better, for free, and the same way each time. LangGraph is the orchestrator.

### The Guide: the agent you talk to

The Guide answers questions in the session. It is a normal coding agent process with our MCP server attached and only read-only tools allowed.

- The session talks to it over the Agent Client Protocol (A16). The agent keeps the conversation, and its answer is streamed to the screen.
- For code questions it calls `la_` tools and cites `path:line`. It never answers from memory about the user's code.
- It cannot start work. It may call `la_propose` with a command such as `/specs src/billing`. The session shows the proposal, and only the user's confirmation runs it.
- A lens (security, database and so on) is added to its prompt when the user picks one or the question matches its keywords.

The conversation is not a LangGraph graph: the agent program already keeps it. LangGraph runs the work that must survive a crash.

### Orchestration with LangGraph

Every stage after indexing has the same shape: **plan the items, let one agent produce each, check it in code, let another agent review it, stop for the user.** Specs are the first stage. When the second one (capabilities) is built, the shared part is extracted from `workflow/stages/specs.py`, not before: two real cases show what is really common.

| Stage | Item | Producer | Reviewer | Gate |
|---|---|---|---|---|
| specs | module | Analyst | Reviewer | approve specs |
| capabilities | group of accepted specs | Domain | Reviewer | approve capabilities |
| design | the system | Architect | Reviewer | approve design |
| plan | capability | Planner | code checks | approve each task |
| migrate | approved task | Migrator | Verifier | accept the diff |

**Events.** The workflow reports what happens as it happens: run started, agent started, agent finished, output rejected, review verdict, gate reached, limit reached. They are plain dataclasses in `workflow/events.py`. The screen and the log read the same events, and nothing depends on receiving them: the store and the checkpoints remain the truth. As built (prompt 03): `Options.on_event` receives them, from several threads at once; an agent counts as finished only after its result is committed; a watcher that fails is logged and the run goes on. `run_specs(options, stop)` takes a stop signal that does what Ctrl+C does.

The workflow is a [LangGraph](https://github.com/langchain-ai/langgraph) graph. Its steps are normal Python functions, so a step can start a coding agent and needs no API key.

```
index ─► estimate ─► [approve budget] ─► specs, wave by wave ─► [approve specs] ─► capabilities ─► ...
                                          │
                                          ├─ Analyst ─► validate ─► Reviewer ─┐   one branch per module,
                                          ├─ Analyst ─► validate ─► Reviewer ─┤   up to --workers at once
                                          └─ Analyst ─► validate ─► Reviewer ─┘
```

| We need | LangGraph provides |
|---|---|
| Parallel agents with a limit | `Send` and `max_concurrency` |
| Stop, crash and resume | SQLite checkpointer |
| Human approval | `interrupt` and `Command(resume=...)` |
| Retries | `RetryPolicy` |
| Live progress | streaming |

This was tested on Windows on 2026-12-22 with LangGraph 1.3.5 and stand-in agents: four parallel workers, one step failing once, and the process killed midway. The run resumed without repeating finished modules, then waited for approval.

As built (task 17): `workflow/stages/specs.py`, run by `workflow/run.py`, a graph of four steps. `plan` reads the index once: the modules, the file dependency graph condensed so a call cycle is one unit, and the waves, dependencies first. `dispatch` starts an `agent_runs` row for each ready module of the current wave, so the run id is in the checkpoint before the agent starts; a unit that depends on a module needing a human waits. `act` (one `Send` per module, `max_concurrency` = `--workers`) makes one agent call, validates it, hashes the module and every cited file on disk again, and saves the spec or review; a run that already finished is read back instead of repeated, so a kill between saving and checkpointing neither repeats the agent nor adds an attempt. `approve` pauses with `interrupt` until `legacy-alchemy approve` resumes it. Checkpoints live in `.legacy-alchemy/workflow.db` (`SqliteSaver`); `RetryPolicy` retries a busy database. Each step's writes take the write lock first (`Store.begin_write`), since in WAL mode a read-then-write transaction fails at once instead of waiting. `langgraph` is imported only when a run starts, and hosted tracing is forced off unless `LEGACY_ALCHEMY_TRACING=1`.

As built (review of tasks 16 and 17): `run` and `approve` hold `.legacy-alchemy/workflow.lock`, an OS file lock (`msvcrt` or `fcntl`) that is released when the process dies, so a second process exits with a message instead of calling the same agent again. Each plan is its own LangGraph thread (`specs-1`, `specs-2`, ...). A `run` after an approval re-indexes and plans again: a spec that is accepted or approved and still matches the module and every cited file is kept without a call, a changed spec is marked `stale` and redone, needs-human modules are tried again, and a module rejected at approval is redone with the rejection reason as feedback. `approve` hashes each module and its cited files again and marks changed specs `stale` instead of approving them; with nothing waiting it exits 1 and starts nothing. A Reviewer timeout or error repeats only the review. A missing source file sends that module to a human and the others go on. Every call, including a failed one, gets a `run_costs` row with the usage it reported, otherwise NULL. `--max-calls N` caps agent calls for the whole plan. The count and the limit are in `workflow.db` beside the run's checkpoints (`store/checkpoints.py`, table `la_call_budget`); a call is counted and committed before its agent starts, so a call whose process is killed counts. At the limit the run pauses with an `interrupt`; a plain `run` keeps the saved limit and makes no call, and only a higher `--max-calls` continues. Ctrl+C stops the running agents through `Runner.stop` (they are in their own process group and do not get Ctrl+C), starts no new one, and leaves the stopped calls for the next `run`; the graph runs in a worker thread so that Ctrl+C reaches the main thread at once on Windows too. A spec counts as current only when the module and every file the Analyst was given, cited or not, hash as they did. Worst case per module: 2 retries after a source change + 2 invalid outputs + 1 rejected review + 2 saved specs + the final call = 8 calls (`MAX_CALLS_PER_MODULE`).

**What we still write**, because it is specific to migration:

- **Waves.** Modules are ordered by the code graph, dependencies first, and call cycles form one unit. A wave starts when the previous one is finished.
- **Context.** Each agent receives one module, its facts and summaries of what it depends on, not the whole codebase.
- **Contracts.** Output is a Pydantic model. Invalid output goes back to the agent with the errors.
- **Runners.** A small adapter per agent: `run(prompt, schema, permissions, limits) -> result, usage`. Claude Code and Codex accept an output schema on the command line; Kiro's output is validated afterwards.

As built (task 16): `workflow/runners.py` defines `RunRequest` (role, prompt, output schema, working directory, time limit, budget), `RunResult` and `Usage`, where an unreported number is None. The tools a role may use come from `ROLE_TOOLS`, not from the caller: the Analyst and Reviewer read files only. `FakeRunner` answers from a function and records how many requests ran at once. `ClaudeCodeRunner` runs `claude --print --output-format json --json-schema ...` with the prompt on stdin, `--tools` and `--allowedTools` set to the role's tools, `--permission-mode dontAsk`, `--permission-prompts none`, `--restricted`, `--strict-mcp-config` and `--no-session-persistence`, in the source root; it stops the process tree when the time limit passes and never passes an option that skips permission checks. The agent returns only the content (`AnalystContent`, `ReviewContent`); the workflow adds the run, module and source hash.

Rules:

- A step may run again after a crash, so saving a result is idempotent, keyed by module and source hash.
- One failing module does not stop the run. After three invalid outputs or two rejected reviews it is marked `needs_human`, and modules that depend on it wait.
- Agents do not chat with each other. Results pass between them as validated data that the user can inspect.

**Without the runner,** a user can still work inside their editor: the MCP tools hand out one module at a time through the same validation. Modules held by an active run are not offered.

### State machines

```
spec:  missing → draft → in_review → accepted → approved       source changed: any → stale
                   ▲         │
                   └─ findings┘

task:  proposed → approved → in_progress → verifying → done
                     ▲                         │
                     └──────── failed ◄────────┘
```

The flow pauses at each approval with a LangGraph interrupt. Approval is a user action in the session, or the `legacy-alchemy approve` command, and is not exposed as an MCP tool. This prevents accidental self-approval. It is not a security boundary, because an agent with shell access could run the command; the prompts forbid it and the event log shows it.

### Verification

The Verifier records the strongest level it achieved and never implies a stronger one:

| Level | Evidence |
|---|---|
| V1 | builds, passes lint, diff stays in scope |
| V2 | tests derived from each cited rule pass |
| V3 | recorded legacy inputs and outputs match |
| V4 | legacy and new programs run side by side on the same data |

V3 and V4 need data or a runtime that users must supply (for COBOL, possibly GnuCOBOL).

## 9. User control

This is what separates the product from asking an agent to "convert this to Java". At any moment the user can answer four questions:

| Question | Command | Source of the answer |
|---|---|---|
| **Where am I?** | the session's status line, `/status` | stage, modules finished, running, waiting and failed, next approval |
| **What will it cost?** | `/estimate` | see below |
| **What has it cost?** | `/cost` | usage reported by each agent, per stage, module and agent |
| **What happens if I change this?** | `/impact <unit>` | the code graph |

**Estimate.** The input size per module is measured, because we build the context ourselves. Output size and retries are not known in advance, so `estimate --pilot 3` runs three typical modules and scales from the result. Estimates are shown as a range, with the assumptions.

**Budget.** `--max-cost` stops new work when the limit is reached. Work already running may finish, so the limit can be exceeded slightly. Claude Code also accepts a limit per call. If an agent does not report its usage, the cost is shown as unknown, never as zero.

**Impact.** For a program, paragraph, table or copybook, it lists direct and indirect callers, shared data, and the affected specs, rules and tasks. It separates certain connections from likely ones, and says so when dynamic calls or unparsed files may hide more. `impact --plan` shows the effect of moving a module to another wave or leaving it out: what must wait, and what needs a bridge between old and new code.

**Decide.** At each approval the user can accept, reject with a comment, edit the result, change the agent or model, skip the module, or stop. Every decision is recorded with its reason.

These live in the session (section 10). A web view may follow after 1.0.

## 10. Interfaces

### The session

`legacy-alchemy` with no arguments opens it. Plain text goes to the Guide; a line starting with `/` is a command.

```
┌ billing-system ─ COBOL 412 files ─ 38/412 specs ─ $4.10 ─ claude-code ┐
│                                                                        │
│ > what happens when a payment is late?                                 │
│                                                                        │
│ Late fees are applied in LATEFEE, called by the nightly job.           │
│ · LATEFEE.cbl:120-164  · NIGHTLY.cbl:88                                │
│ Proposed: /specs LATEFEE.cbl   [Enter] run  [Esc] dismiss              │
│                                                                        │
│ > /specs src/billing                                                   │
│ specs-3  wave 2 of 5     12 accepted   2 running   1 needs you         │
│   ● LATEFEE.cbl    Reviewer    0:41                                    │
│   ● INTCALC.cbl    Analyst     1:12                                    │
│   ! CUSTMNT.cbl    rejected twice: rule 004 is not supported           │
├────────────────────────────────────────────────────────────────────────┤
│ >                                                                      │
└ /help ─ Ctrl+C stop agents ─ Ctrl+D quit ──────────────────────────────┘
```

| Command | Purpose |
|---|---|
| `/index [path]` | index the source |
| `/specs [path]`, `/stop`, `/continue` | run the spec stage, stop it, continue it |
| `/approve`, `/reject <reason>` | answer the current gate, after reading what is waiting |
| `/spec <module>`, `/rules <text>` | read specs and rules |
| `/callers`, `/callees`, `/impact <unit>` | facts from the graph; no agent, no cost |
| `/estimate`, `/cost`, `/status` | user control (section 9) |
| `/lens <name>`, `/agent`, `/model` | how the Guide works |
| `/help`, `/quit` | |

How it looks is decided in [`docs/design/`](design/README.md), with pictures. The drawing above shows only what is on the screen.

Rules:

- The user can keep asking questions while agents work.
- Opening the session never starts an agent. The first command that costs money in a session says so and asks.
- Quitting stops running agents cleanly. Reopening shows where the work stopped.
- Without a terminal (a pipe, CI) `legacy-alchemy` prints help and exits. It never hangs.

As built (prompt 05): `tui/` is a Textual app that owns a `Session`, sends it lines and shows its events. Lines are submitted from one helper thread, so typing never waits for the index. Everything that is shown is cleaned of control characters and is never read as markup (`blocks.py`). All colours and signs are in `theme.py`. The light theme is chosen by the terminal's `COLORFGBG` or by `/settings`; other terminals start dark. Enter alone answers a question about starting agents, never one about approving.

As built (prompt 04): `session/` is the engine without a screen. `Session.submit(line)` returns at once and every result is an event: a workflow event, or `Text`, `Table`, `Problem`, `ConfirmNeeded`, `Busy` or `Idle`. Quick commands run in the caller's thread, long ones in one background thread, so there is one run at a time and reading goes on. `ConfirmNeeded` comes before the first agents of a session and before an approval; only the next line `yes` answers it. An approval is for exactly the specs that were shown. The command table is `COMMANDS` in `commands.py`. `run`, `approve` and `status` use this engine.

### Scripted commands

For CI and scripts only, each a thin call into the same engine: `init`, `index` (`analyze` stays as an alias), `run`, `approve`, `status`, `spec list|show|export`, `search`, `grammars`, `install`. Read commands accept `--json`. New features go to the session first and get a command only when a script needs one.

### Installing into a coding agent

`legacy-alchemy install` connects the coding agents of a project to our MCP server and gives them instructions. The agents differ only in data (which file, which format, which folder), so each is an entry in `resources/agents.toml` and there is no adapter class.

The changes are planned first and written after: every file is read and checked, then shown, then written with a backup. A file that cannot be parsed stops everything. `--dry-run` shows the plan. `uninstall` finds our server entry by its name and our instructions by their content, so no record of what was written is needed; a file the user edited is kept.

| Agent | MCP configuration | Instructions |
|---|---|---|
| Claude Code | `.mcp.json` | `.claude/skills/` |
| Codex | `.codex/config.toml` | `.agents/skills/` |
| Antigravity | `.agents/mcp_config.json` | `.agents/skills/` |
| Kiro | `.kiro/settings/mcp.json` | `.kiro/steering/*.md` |
| Cursor | `.cursor/mcp.json` | `.agents/skills/` |
| GitHub Copilot | `.mcp.json` | `.github/skills/` |

Formats checked on 2026-12-25 (`docs/kiro/02d-install-everywhere.md`). The files belong to the project, so the desktop app and the command-line program of an agent read the same ones.

Prompts are written once in `resources/agents/` and rendered per host. Configuration refers to a command on `PATH` or `uvx`, never to an absolute virtual-environment path, so it can be committed. Deviation (task 4): `install --absolute-path` opts in to this environment's absolute server path, for users who cannot put `legacy-alchemy-mcp` on `PATH`; `install` warns when the command is not on `PATH`.

### MCP tools

The existing `la_` tools remain. New: `la_graph_callers`, `la_graph_callees`, `la_graph_impact` and `la_propose`; later `la_rule_*`, `la_plan_*`, `la_trace`. Conventions:

- Structured output with `generation`, `truncated` and `next_cursor`.
- Default response budget of about 8,000 tokens. Large results are paged.
- Errors state the cause and the next call to make.
- Tools are marked read-only or not, so hosts can auto-approve safe ones.
- The project directory is optional when the server was started for one project.

## 11. Quality attributes

**Security and privacy**
- LangGraph includes a client for LangSmith, a hosted tracing service. The workflow turns tracing off explicitly unless the user opts in, and a test checks this.
- Agents run with the least access they need: Analyst and Reviewer cannot edit files, and each Migrator works in its own git worktree. Options that skip all permission checks are never used.
- No telemetry and no network calls, except `languages build`, which fetches grammars at pinned commits (and, for some, the tree-sitter CLI through `npx`). Source leaves the machine only through the user's own agent.
- Legacy source is untrusted input. A comment may contain instructions aimed at a model, so excerpts are delimited as data and prompts say to ignore instructions in them. This reduces the risk; human gates are the backstop.
- Paths are confined to the source root after resolving symlinks. Cypher is read-only.
- Grammars are native code running in-process. Release builds use reviewed, pinned commits with recorded checksums.
- Likely secrets in source are masked in tool output by default.

**Scale.** The design target is one million lines on a laptop. Parsing uses a process pool, indexing is incremental, and queries are paged. Performance budgets are set from a benchmark, not guessed.

**Accuracy.** Each validated language has a hand-labelled sample. CI reports edge precision and recall, and a drop fails the build. Published figures always name the corpus and commit.

**Compatibility.** Python 3.11+, on Linux, macOS and Windows. All file access states UTF-8 explicitly; legacy source is decoded by detection, with EBCDIC configured explicitly.

**Testing.** Unit tests for core, conformance per language, contract tests per tool, an install and uninstall test per coding agent, snapshots of the CLI and MCP surface, crash and resume tests for the workflow, and one end-to-end scenario with a fake agent so that CI needs no model.

## 12. Reuse before building

Rule: **write only what is specific to understanding and migrating legacy code.** Before adding more than about 100 lines of general-purpose code, look for a maintained library with a compatible licence and record the outcome here.

| Need | Decision | Why |
|---|---|---|
| Orchestration, retries, resume, approvals | **LangGraph** | tested for our case (section 8); replaces our planned queue |
| Contracts and validation | **Pydantic** | already installed with `mcp`; replaces hand-written `from_dict` checks for new code |
| Ordering, cycles, paths | **NetworkX** | in use since task 10 (`services/query.py`); no own ordering code is left |
| Tables and columns in SQL | **sqlglot** | in use since task 14 for embedded SELECT and INSERT text (`parsers/query_driven.sql_tables`). Host variables such as `:WS-ID` are rewritten first and `SELECT ... INTO` targets removed; a statement it cannot read gives a warning and no tables. COBOL `EXEC SQL` tables still come from the grammar |
| Parsing | **tree-sitter** | in use |
| Ready-made grammars | **tree-sitter-language-pack** (MIT, prebuilt wheels), per language | Checked 2026-12-24 at 426 grammars: it has `abl`, `ada`, `cfml`, `fortran` and `pascal`. It has no PowerBuilder, PL/SQL, VB6, RPG or JCL (`vb` is VB.NET). Its COBOL grammar failed on a CICS and SQL sample that ours parsed, so COBOL keeps ours |
| Talking to coding agents | **Agent Client Protocol**, with its Python SDK `agent-client-protocol` (Apache-2.0) | An open protocol for driving coding agents: sessions, streamed answers, MCP servers, permission requests. Kiro CLI, Gemini CLI, Copilot CLI and Antigravity CLI (`agy acp`) speak it themselves; Codex and Claude have adapters. One client instead of one runner per agent (A16). To be proven in prompt 07 |
| Isolating parallel changes | **git worktrees** | built into git |
| Interactive session | **Textual** | MIT, by the authors of Rich, supports Windows, has a test driver (`run_test`) and streaming Markdown. Checked 2026-12-24: 8.2.8 needs `rich>=14.2`, and we use 15.0 |
| A ready-made agent terminal | not **Toad** | It is what we want to look like (Textual and ACP, by the author of Textual), but it is AGPL-3.0, needs Python 3.14 and does not run on Windows without WSL. Learn from its design; copy no code, since we are MIT |
| Other COBOL analysis | not now: **ProLeap parser** (MIT), **cobol-rekt** (MIT) | Good, but both need Java. Useful to check our facts against. The ProLeap *analyzer* is AGPL: do not use it |
| Large-scale refactoring, code property graphs | not **OpenRewrite** or **Joern** | Made for modern languages. OpenRewrite may help on the target side in prompt 12 |
| Output of scripted commands | **Rich** | in use |
| Running COBOL for comparison | **GnuCOBOL** | optional; does not cover CICS |
| Database access and migrations | keep ours | small, finished and tested; replacing it is more work than keeping it |
| COBOL and PowerBuilder resolvers, impact, traceability | **ours** | this is the product |
| Python as a source language | remove | not legacy (A15) |

### Related projects, and where we fit

Checked 2026-12-24.

- **AWS Transform** (commercial, AWS) covers COBOL, PL/I and JCL. Since June 2026 it extracts business rules traced to source lines, groups them by business function and generates requirements and code.
- [Legacy-Modernization-Agents](https://github.com/Azure-Samples/Legacy-Modernization-Agents) (Microsoft sample, MIT, .NET) converts COBOL to Java or C# with a dependency graph.
- [cobol-rekt](https://github.com/avishek-sen-gupta/cobol-rekt) (MIT, Java) is a reverse-engineering toolkit for COBOL.
- [cobol-modernization-agents](https://github.com/fabioalvesalmeida/cobol-modernization-agents) (Apache-2.0) extracts cited rules with human review.

**Rules cited to source lines are therefore no longer special for COBOL.** What we did not find elsewhere in one open-source tool:

1. It runs on the user's machine, with the agent they already have, and is not tied to a cloud.
2. It covers languages the large vendors leave out. PowerBuilder is the clearest case: its migration tools are commercial, and we found no open one.
3. One view across languages, for example a PowerBuilder client that calls PL/SQL.

COBOL proves the quality, because public samples exist. PowerBuilder is where this project can lead.

## 13. Decisions

| # | Decision | Reason | Cost |
|---|---|---|---|
| A1 | Coding agents do all reasoning, started by us or by the user | no keys in our code, works with several agents | quality varies by agent; validation must be strict |
| A2 | One IR and one parser engine | the two stacks already diverge | an up-front merge with no visible feature |
| A3 | Relate is canonical for legacy-code context; SQLite is canonical for work history. **Supersedes the earlier SQLite-graph decision.** | graph traversal and Cypher belong in a graph database; workflow events and checkpoints need transactional history | two stores need stable entity ids and explicit graph generations |
| A4 | **LangGraph runs the workflow. Replaces the custom work queue** | parallel steps, retries, checkpoints and approvals already exist and are tested | about 40 installed packages including its dependencies; tracing must be switched off |
| A5 | Rules are structured records with ids | traceability and coverage | stricter spec format; existing specs need conversion |
| A6 | Only a person approves, in the session or with `approve`; never an MCP tool | clear accountability | an extra step |
| A7 | `install` plans its changes before writing; a coding agent is an entry in `resources/agents.toml` | safe, testable, reversible; a new agent needs no code | an agent with an unusual format needs code after all |
| A9 | User control (stage, cost, impact) comes before conversion | it is the main reason to use the product | conversion arrives later |
| A10 | **The session is the product; commands are for scripts. Replaces the command list as the main interface** | users want to ask, start, watch and approve in one place | a UI to maintain; Textual is a new dependency |
| A11 | The session engine emits events and knows no UI | the terminal, tests and a later web view share it | one more layer |
| A12 | One spec system: the workflow's tables | today two exist and disagree | older Markdown specs are not imported; they stay on disk |
| A13 | The Guide is a coding agent with read-only tools that can propose, not act | conversation without API keys; no accidental cost or approval | the answer speed is the agent's |
| A14 | Code orchestrates, agents reason. No Orchestrator agent | ordering, retries and limits must be predictable | less flexible than a model that plans |
| A15 | Only legacy languages are parsed. Python support is removed | it is not legacy, and it costs about 1,200 lines and shapes the design | tests need other samples, and CI must build grammars |
| A16 | One protocol (ACP) to talk to agents, instead of a runner for each | far less code of our own; Kiro is supported natively | a young protocol; read-only access must be proven per agent. The Claude Code runner stays until then |
| A17 | **Microkernel**: languages, agents, lenses and stages are plug-ins around a small core | add a language or an agent without changing the core; contributors work in one folder | the interfaces must stay stable |
| A18 | The look is designed first and written down in [`docs/design/`](design/README.md) | a professional and accessible product, not a side effect | screens are checked against it |
| A19 | **Completeness before conversion**: `services/coverage.py` lists the code that no rule cites | a spec that leaves something out looks like a complete one, and general tools do not report it | paragraphs that need no rule are listed too |
| A8 | COBOL first, then PowerBuilder | COBOL has public sample applications to measure against; PowerBuilder is where fewest others are | other languages wait |

## 14. Main risks

| Risk | Response |
|---|---|
| Plausible but wrong specs | citations, independent Reviewer, human approval, visible confidence |
| Grammar gaps on real dialects | partial-parse reporting, measured recall, fixtures contributed by users |
| Scope is large for one maintainer | one language end to end before widening; see roadmap |
| The session becomes the new boilerplate | it holds no logic; the import test and a line budget per prompt (`docs/kiro/`) keep it small |
| Too much is built before anyone knows it helps | prompt 09 compares it with a plain coding agent before stages 2 to 5 are built |
| Agent command-line options change | one small runner per agent, contract tests, `doctor` |
| Host configuration formats change | small adapters, contract tests, `doctor` |
| Anthropic's terms | Its documentation does not permit third-party developers to offer Claude.ai login, or to route requests through users' subscription plans; users may sign in to the unmodified Claude Code themselves. We never touch credentials, we document API keys as the way to use Claude, and **the maintainer asks Anthropic before the first release** |
| Grammars without a licence file | The PowerBuilder and VB6 grammars declare MIT in `package.json` but include no licence text or copyright line. Ask their authors to add it before we ship compiled copies |
| `relate-db` stalls or changes its API | pin the supported major version, keep one adapter, test all platforms, and retain deterministic reindexing from source |
