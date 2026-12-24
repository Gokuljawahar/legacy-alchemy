# 08. Cost and limits

**Goal.** No surprise bills. The user knows the likely cost before, sees it during, and can set a limit that holds.

## Steps

1. `/estimate [path]`: `services/estimate.py` builds the real Analyst input of each module and measures its size. No agent runs. Output size and retries are not known, so show a range and the assumptions.
   Use this project's own recorded runs (`run_costs`) to scale it when there are any. Without them, show input size and number of calls, and **no invented price**.
2. `/estimate --pilot 3` runs three typical modules (small, middle, large) after confirmation, and scales from them. Their specs are kept.
3. `/cost`: by stage, agent, model and module. Say how many calls did not report usage.
4. A spending limit for the run, next to the existing call limit (`CallBudget` in `store/checkpoints.py`). At the limit, running agents finish, no new one starts, and the session says how to go on. The limit is saved with the run.
5. The status line shows the cost so far. The confirmation before a run shows the estimate and the limit.

## Take care

- Calls that did not report a cost make the total a minimum. Show "at least $4.10", and count them against the call limit so that the run still ends.
- Work already running can pass the limit slightly. Say so in the help text.
- Do not put model prices in the code. They go out of date.

## Line budget

About 300 lines.

## Try it yourself

The maintainer runs `/estimate`, then `/specs` with a limit low enough to be reached, raises it and continues. No module may be paid for twice.
