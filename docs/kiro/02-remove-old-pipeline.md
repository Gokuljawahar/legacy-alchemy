# 02. Remove the old pipeline

**Goal.** One way to index, one way to write specs, one place for progress. Less code.

## What goes

| File | Lines | Why |
|---|---|---|
| `agents/orchestrator.py` | 207 | a progress bar around `index_project` |
| `agents/archaeologist.py` | 141 | guesses a tier from file names; no model |
| `agents/spec_writer.py` | 343 | second spec system, replaced by the contracts and tables |
| `store/progress.py` | 535 | second record of progress |
| most of `agents/lenses.py` | 546 | computes checklists for `ask`, which calls no agent |

The Markdown files in `resources/agents/lenses/` stay. Prompt 07 adds them to an agent's prompt.

## Steps

1. For each file, list who uses each public function, and where that need goes: replaced by what, or dropped. Include the tests. **Stop and show me the table.**
2. `analyze` calls `index_project` directly and prints files, languages, units, connected and unconnected calls, and files not fully parsed with the reason. Add `index` as its new name; `analyze` stays as an alias.
3. `la_spec_next`, `la_spec_context` and `la_spec_write` use `workflow/context.py`, `contracts/specs.py` and `store.specs`:
   - `la_spec_context` returns the same `AnalystInput` that the workflow gives its Analyst
   - `la_spec_write` takes `AnalystContent` and returns the contract's errors, naming the field
   - the spec is saved as `draft`, and the next `run` has it reviewed instead of writing it again
   - a module that an active run is working on is not offered
4. `search` looks through unit names, spec purposes and rule statements. It no longer needs summaries.
5. `la_memory_set` and `la_memory_get` keep working on the `agent_memory` table through a small repository in `store/repos.py`.
6. Remove `ask`. Say in `CHANGELOG.md` that the session replaces it (prompt 07).
7. Delete the files. Remove the `agents` layer from `tests/test_import_direction.py`. Move the lens loader (parse and validate the Markdown) to where it is used, or drop it until prompt 07 if nothing uses it.
8. Update `README.md`, `.kiro/steering/legacy-alchemy.md` and `resources/` texts that describe the removed parts.

## Take care

- **Do not drop tables or delete user files.** The old tables stay in the database, unused. Migrations 0001 to 0008 must not change.
- An existing project must still open after the update. Test it with the databases in `tests/fixtures/state_db`.
- Files that were not fully parsed must still be reported as "unknown", not "absent" (`tests/test_partial_files.py`). That behaviour matters; keep its tests, against the index.
- `init.py` and `install.py` stay.
- This can be two pull requests: steps 2 to 5 first, then 6 to 8.

## Line budget

At least 1,200 fewer lines in `src/` overall. Report the number.

## Try it yourself

`legacy-alchemy init`, `index ./src`, `status`, `search <word>` in a project with COBOL files. Then grep `src/` for `MigrationState`, `archaeologist` and `run_pipeline`: no result.
