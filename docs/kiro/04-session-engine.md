# 04. The session engine

**Goal.** Everything the session can do, without a screen. The terminal UI (05), the scripted commands and the tests all use it.

## Shape

```python
class Session:
    def __init__(self, project: Path, runner: Runner, emit: Callable[[SessionEvent], None]): ...
    def submit(self, line: str) -> None:   # returns at once; results arrive as events
    def close(self) -> None:               # stops agents cleanly
```

- `session/commands.py`: a plain dictionary from command name to function, help text and whether it costs money. `/help` is made from it.
- `session/engine.py`: parses the line, runs quick commands directly and long ones in one worker thread, passes workflow events on.
- `SessionEvent` is a workflow event (03) or one of a few of its own: `Text` (Markdown), `Table`, `Problem`, `ConfirmNeeded`, `Busy`, `Idle`.

## Commands in this prompt

`/index [path]`, `/specs [path]`, `/stop`, `/continue`, `/approve`, `/reject <reason>`, `/spec <module>`, `/rules <text>`, `/callers <unit>`, `/callees <unit>`, `/impact <unit>`, `/status`, `/help`.

Plain text answers "Questions come with the next version" until prompt 07.

## Steps

1. Show me the command table and the event list. **Stop.**
2. Build the engine with tests that drive it only through `submit` and the received events.
3. Make `run`, `approve` and `status` in `cli.py` use it, so there is one path. Remove the code this replaces.

## Behaviour to get right

- One workflow run at a time. A second `/specs` says what is running and does nothing else. Read commands work while agents run.
- The first command in a session that starts agents emits `ConfirmNeeded` with the number of modules and the most calls it can take. Nothing starts before the answer.
- `/approve` and `/reject` first show what is waiting. Approval applies to exactly what was shown: if it changed since, show it again instead of approving.
- `/reject` needs a reason; the agents get it as feedback. The author is the git user name, or the system user.
- `/specs <path>` runs only the modules under that path **and what they depend on**. Say how many were added and why.
- A unit name that matches several units lists them with their location. Never pick one.
- `/impact` separates certain from likely effects and says what it cannot see. `services/query.py` already returns this.
- An unknown command suggests the nearest one (`difflib`). Unexpected errors become a `Problem`; the session goes on.
- If another process holds the project lock, say so and keep read commands working.

## Take care

- `/specs <path>` is new for the workflow: `plan` takes every module today. Limit the plan, not the later steps. Resuming a run keeps its original selection.
- SQLite connections belong to the thread that opened them.
- `session/` must not import `textual`, `rich` or `click`. Add the layer to `tests/test_import_direction.py`.

## Line budget

About 450 lines.

## Try it yourself

`legacy-alchemy run` and `approve` behave as before. A 20-line script with a `FakeRunner` can index, run, approve and print a spec through `submit` only. Include that script as a test.
