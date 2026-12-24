# 03. The workflow says what it is doing

**Goal.** While agents run, other code can follow along and stop them. Today `run` is silent until it ends, which is why nobody notices that LangGraph runs several agents.

## What exists

`workflow/specs.py` (1,021 lines) is a LangGraph graph: `plan → dispatch → act → dispatch`, with `pause` and `approve` as interrupts. It is tested against crashes, kills, call limits and changed sources. **Do not rewrite it.** Its tests in `tests/workflow/` must pass unchanged, apart from import paths.

## Steps

1. Add `workflow/events.py`: frozen dataclasses, each with the thread id and a time.
   `RunStarted` (modules, waves), `WaveStarted`, `AgentStarted` (run id, role, module), `AgentFinished` (outcome, usage, seconds), `OutputRejected` (errors), `ReviewDone` (verdict, findings), `ModuleDone` (accepted or needs a human, reason), `GateReached` (what is waiting), `LimitReached`, `RunStopped`.
   Start with these. Leave out any that nothing would show.
2. `Options` gets `on_event: Callable[[Event], None] | None`. The nodes call it. No event bus.
3. `run_specs` accepts a stop signal from its caller (a `threading.Event`). Ctrl+C sets the same one. After a stop from outside, the state must be the same as after Ctrl+C: agents killed, calls made again by the next run.
4. Split the file, moving code without changing it: `workflow/stages/specs.py` (plan, dispatch, the two agent steps, routing) and `workflow/run.py` (threads, checkpoints, invoke, resume, stop, report). Do this in its own commit so that the diff can be read.
5. `legacy-alchemy run` prints one line per event.

## Take care

- `act` runs in several threads. `on_event` is called from them; say so in its docstring.
- An exception in `on_event` must not break a run or lose a result. Test it.
- Events are for watching. After a crash, everything must still come from the store and the checkpoints. Never store state only in an event.
- Emit `AgentFinished` after the result is committed, not before. Otherwise the screen can show something that a crash undoes.
- Do not build a general "stage" framework. Prompt 10 does that when a second stage exists.

## Tests

With `FakeRunner`: the order of events for one accepted module; for one that is rejected once; for two modules at once; for a call limit; for a stop while two agents run (no process left, next run finishes).

## Line budget

About 200 new lines. The split adds almost none.

## Try it yourself

`legacy-alchemy run --workers 3` on three small modules shows several agents starting before the first one ends. The maintainer runs it.
