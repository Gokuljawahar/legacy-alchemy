# 06. Watch and steer the agents

**Goal.** The user sees several agents working, can stop them, and approves the result without leaving the session.

The screens "Agents at work" and "Review and approve" in `docs/design/README.md` show the result, also for a small window. Follow them.

## Steps

1. A live block for a running workflow, updated in place:
   - run id, wave, and counts: accepted, running, waiting, needs you
   - one line per running agent: module, role, seconds
   - modules that need a person, with the reason in one sentence
   When the run ends the block stays in the conversation as a short summary.
2. The approval view. When a gate is reached, show what is waiting: module, number of rules, low-confidence rules, open questions, and what the Reviewer said. The user can open each spec, and from a rule open the cited source lines.
3. Approving or rejecting some modules and not others. Today the whole run is approved or rejected at once. Extend `approve` in the workflow to take a list. Rejected modules are redone with the reason; approved ones are not touched.
4. On opening a project with unfinished work, one line says so and names the command to continue. Nothing starts by itself.

## Take care

- With 400 modules the screen must stay readable and fast. Show the running agents and the problems, not every module. `/status` lists the rest.
- Update the block at most a few times a second.
- The source view reads the file as it is now. If its hash is not the one the spec was written from, say so instead of showing wrong lines.
- Partial approval changes the workflow's saved state. Runs that an older version left at the gate must still be answerable. Write a test that resumes such a checkpoint.
- Approval is always an explicit action on named modules. Enter on an empty line must never approve.

## Tests

With `FakeRunner`: three agents at once are visible; stop, quit, reopen, continue; approve two and reject one, then the next run calls agents only for the rejected one and what depends on it.

## Line budget

About 350 lines.

## Try it yourself

The maintainer runs `/specs` on three or four real modules, stops halfway with Ctrl+C, quits, reopens, continues, reads a cited line and approves.
