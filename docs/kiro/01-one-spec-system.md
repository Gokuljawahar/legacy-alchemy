# 01. One spec system: show what the agents wrote

**Goal.** After `legacy-alchemy run`, the user sees the specs. Today they do not.

## The bug

`run` (LangGraph, `workflow/specs.py`) saves specs in the tables `specs`, `spec_rules`, `rule_citations` and `reviews`. But `status`, `spec list`, `spec show`, `spec export`, `la_status`, `la_spec_list` and `la_spec_read` read `.legacy-alchemy/specs/*.md` and the old `modules` table (`store/progress.py`). So after a complete and approved run, `spec list` prints "No specs generated yet".

## Steps

1. Write the failing test: run the workflow with the fake agents in `tests/workflow/helpers.py`, approve it, then call `spec list`, `spec show`, `status` and the three MCP tools. All must show the approved spec. **Stop and show me the failure.**
2. Add `services/specs.py`. It reads through `store.specs` and offers:
   - the current spec of each module with its status, number of rules, last review findings and location
   - one spec rendered as Markdown: every rule with its id, statement, confidence and `path:start-end` citations
   - counts per status, including modules that have no spec
3. Make the commands and MCP tools above use it. No SQL outside `store/`.
4. When a spec is approved, write its Markdown to `.legacy-alchemy/specs/`. The file is output only; nothing reads it back. If a file with that name from the old system exists, move it to `.legacy-alchemy/specs/old/`. Never delete it.
   The approval in the database must hold even if writing the file fails; report the failure.
5. `spec export` writes from the tables, not by copying files.

Leave `la_spec_next`, `la_spec_context`, `la_spec_write` and `analyze` alone. Prompt 02 handles them.

## Take care

- A module can have several rows in `specs` (attempts, stale versions). Decide which is "current" once, in `services/specs.py`, and test it: approved, then stale, then rewritten.
- `status` must show accepted, waiting for approval, needs a human, stale and missing as different things.
- Two modules can have the same file name in different folders. Their Markdown files must not collide.

## Line budget

About 250 new lines. `cli.py` and `mcp_server.py` should get shorter.

## Try it yourself

In a small project: `init`, `analyze`, `run`, `approve`, `spec list`, `spec show <name>`. This one uses the real agent, so the maintainer runs it.
