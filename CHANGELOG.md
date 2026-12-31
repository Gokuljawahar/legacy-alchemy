# Changelog

Notable changes for users. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/). Before 1.0, minor versions may contain breaking changes.

## Unreleased
### Added
- VB6: forms, controls, procedures, functions and properties are in the graph (experimental). Calls are read but not yet connected to their targets.
- PL/SQL: packages, procedures, functions, triggers and table access are in the graph (experimental). Calls are read but not yet connected to their targets.
- COBOL: `READ`, `WRITE`, `REWRITE` and `DELETE` on ordinary files are in the graph, with the file each record belongs to. Before, only CICS and SQL were. Projects are parsed again once.
- COBOL files are connected to the datasets their JCL steps give them.
- `/gaps` in the session and the MCP tool `la_gaps` show which paragraphs, functions, events and steps no business rule cites. Files that could not be read are named, never counted as complete. No model is asked. The Reviewer gets the same list, `/approve` shows the number, and `la_spec_write` returns it.
- `legacy-alchemy` without a command opens an interactive session in the terminal: read the source, ask who calls what, start and stop the agents, read and approve specs, with history, completion, a dark and a light theme and plain signs. In a folder without a project it offers to create one. Without a terminal it prints help. New dependency: `textual`.
- `legacy-alchemy run` says how many modules it will work on and how many agent calls that can take before it asks. When every spec is approved and current, it says so and starts nothing.
- `legacy-alchemy run` prints what happens while it works: each wave, each agent that starts, and each module that is accepted, rejected or needs you.
- `legacy-alchemy install` connects Claude Code, Codex, Antigravity, Cursor and GitHub Copilot as well as Kiro, in their apps and in the terminal. Without `--agent` it finds the installed ones, shows the changes and asks; before, it always wrote the Kiro files. `--dry-run` only shows the changes.
- `legacy-alchemy uninstall` removes what `install` added and keeps files you edited.
- `legacy-alchemy run` writes and reviews a spec for every module with Claude Code: an Analyst and a Reviewer per module, read-only, up to `--workers` at once, dependencies first, a call cycle as one unit. A module with three invalid outputs or two rejected reviews needs a human, and the modules that depend on it wait; the others go on. A stopped or crashed run resumes without repeating finished modules. It asks before starting agents, because they use your subscription.
- `legacy-alchemy approve --author NAME --reason "..."` (or `--reject`) answers the approval the run waits on. It is not an MCP tool. A spec whose source changed after its review is marked stale and not approved. With nothing waiting, it says so and exits 1.
- `legacy-alchemy run --max-calls N` stops after N agent calls for the whole run, counted across resumes; a call whose process was killed counts. The limit is saved with the run: a plain `run` keeps it, and a higher `--max-calls` continues. One module takes at most 8 calls.
- Ctrl+C during `run` stops the running agents and starts no new ones. The next `run` makes the stopped calls again.
- A spec is redone, and not approved, when any file the Analyst was given changed, such as a copybook no rule cites.
- Only one `run` or `approve` works on a project at a time. A second one exits with a message.
- A `run` after an approval plans again: unchanged specs are kept without calling an agent, changed and new modules are done, needs-human modules are tried again, and rejected specs are redone with the reason as feedback.
- New dependencies: `langgraph` and `langgraph-checkpoint-sqlite`. Hosted tracing stays off unless `LEGACY_ALCHEMY_TRACING=1`.

### Removed
- `ask` is gone. The interactive session replaces it: ask in plain language and get answers with their sources (work order prompt 07). The lens files in `resources/agents/lenses/` stay for it.
- The old pipeline: the Archaeologist (it guessed a tier from file names), the second spec system behind `la_spec_write`, and the progress table. The old tables stay in the database, unused.

### Changed
- `legacy-alchemy index` (`analyze` is another name for it) indexes directly and reports files, languages, units, connected and unconnected calls, and the files not fully parsed with the reason. Unchanged files are not parsed again; `--force` parses every file.
- `status`, `spec list`, `spec show`, `spec export` and the MCP tools `la_status`, `la_spec_list` and `la_spec_read` show the specs `run` wrote, with their state: accepted, waiting for approval, needs a human, stale or missing. An approved spec is also written as Markdown to `.legacy-alchemy/specs/`; an older file with the same name is moved to `specs/old/`.
- `la_spec_context` returns the input `run` gives its Analyst, and `la_spec_write` takes the spec as JSON, checks it against that input and saves it as a draft that the next `run` has reviewed. Errors name the field. A module that a working `run` is on is not offered by `la_spec_next`.
- `search` and `la_search` look through unit names, spec purposes and rule statements, as plain text.

- The SQLite state database is upgraded to schema 9 for workflow history. Agent runs and specs now record the immutable Relate graph generation that supplied their context. Obsolete SQLite graph tables and repository code are removed; the pre-migration database is kept as `state.db.bak-v<old version>`, and `index` rebuilds `code.rl` from source.

- `index` writes parsed files, units, calls, includes, data access, diagnostics and the parse cache directly to Relate. Product graph queries and MCP tools read that same graph. SQLite stores workflow history, not legacy-code context.

- `.legacy-alchemy/code.rl` is the canonical, local code graph. Each index builds and commits a complete temporary Relate generation, then atomically replaces it. A missing or damaged graph requires `index`; reads never reconstruct it from SQLite.
- `ask` prints graph facts and lens checklists instead of role-agent findings. Each of the 17 roles is now a lens file with the same id, so `--role`, `--list-roles`, `--max-roles` and `--no-save` work as before. A finding's conditional concerns are now checks to read against the facts, and the "Additional context" block is replaced by "Graph facts" (file counts are of distinct files).
- Tables in PowerBuilder embedded SQL are read with sqlglot instead of pattern matching. A statement it cannot read is reported as a warning and gives no tables.
- New dependencies: `pydantic` (already installed with `mcp`) and `sqlglot`.

- `grammars list` no longer calls ABAP, COBOL copybooks, Delphi, JCL, PL/SQL and VB6 `validated`: they have no query file yet, so their files are listed but not parsed. They are now `experimental`.

- COBOL and PowerBuilder are `beta`, not `validated`, until their accuracy on real code is hand-checked (`docs/LARGE_CODEBASES.md`).

### Fixed
- JCL: `INCLUDE MEMBER=` statements are read. What the member holds is not read into the job yet (#15).
- PowerBuilder: `call u_cb::clicked`, naming an ancestor, connects to the ancestor's event instead of being `receiver-type-unknown` (#37).
- PowerBuilder: old-style `on clicked` … `end on` blocks are events, so the calls in them come from the event, not from the object around it (#41).
- PowerBuilder: a call to a global function (`.srf`) is `global-function`, not `create-object`, goes to the function, and checks the number of arguments (#39).
- COBOL: `PERFORM FOREVER`, `EXIT PERFORM CYCLE` and a scope end after `EXIT PERFORM` are no longer recorded as calls to paragraphs (#31).
- COBOL: a `CALL` to a program outside the project is `program-not-in-project` even when another file has syntax errors. It is `partial-module` only when a file that was not fully read could hold the target, by its name or a PROGRAM-ID in it (#30).
- Grammars are compiled for any processor of the platform. Before, a grammar built on a newer machine could crash Python on an older one ("illegal instruction").
- Run costs now name the model. Claude Code's result has no top-level `model`; the model names are the keys of `modelUsage`. Several models are joined with `+`.
- Each agent run records when the agent actually started (`agent_started_at`, schema 8), apart from when it was queued, so durations no longer include the wait for a free worker.
- PowerBuilder: a call to an overloaded function goes to the version whose parameter count matches the call. When several versions match, the call is `unresolved` (`ambiguous-overload`) instead of going to the first one.
- PowerBuilder: a plain call such as `Close(this)` no longer connects to an event of the same name. Only calls written with `Event`, `call ancestor::event`, `TriggerEvent` or `PostEvent` reach events.
- COBOL: `CBL` and `PROCESS` compiler-options lines before the program are no longer syntax errors.
- PowerBuilder: an `on m_x.create` or `on m_x.destroy` block belongs to `m_x`, not to the object around it. When the file does not declare `m_x` (an item inherited from the ancestor menu), the block gets a warning and no owner, and its `call super::` is `unresolved` (`owner-not-declared`). Event calls go to the nearest event and are never `ambiguous-overload`.
- A warning no longer makes a file count as partly parsed.

- `init` no longer crashes when the target is on another Windows drive (#13, thanks @SARTH-SINGH).
- Text files are always read and written as UTF-8 (#12, thanks @SARTH-SINGH).
- `install` stops instead of overwriting an `mcp.json` it cannot parse, and backs up files before changing them (#6).
- The supported `mcp` version is now 2.x. The server never worked with 1.x (#7).
- Output no longer crashes on consoles that cannot display a symbol.
