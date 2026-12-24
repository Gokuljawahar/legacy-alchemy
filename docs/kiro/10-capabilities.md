# 10. Capabilities

**Review this prompt against the result of 09 before using it.**

**Goal.** Turn many module specs into a few business functions, such as "Interest calculation", that a business person can check.

## Steps

1. Contracts in `contracts/capabilities.py`: name, purpose, the modules involved, the rules it contains **by id**, data it owns, connections to other capabilities, open questions. The agent may only use rule ids it was given. It cannot add a rule.
2. Grouping. Propose groups in code from the graph (calls, shared data) with NetworkX. The Domain agent names, splits and merges them. Show me the groups for the sample from 09 before you write the agent step. **Stop.**
3. The stage: Domain agent, code checks, Reviewer, gate. This is the second stage with the same shape, so **now** extract what it shares with `workflow/stages/specs.py`: waves, calls, retries, limits, events, gate. The spec stage's tests must pass unchanged.
4. Code check: every accepted rule is in exactly one capability, or excluded with a reason. List the missing ones in the error.
5. Next migration for the tables. Session: `/capabilities`, and the gate view from 06.
6. A changed module spec makes its capability stale.

## Take care

- Rules shared by several programs through a copybook appear more than once. Decide with me how duplicates are joined before writing code.
- If extracting the shared part makes the spec stage harder to read, extract less.

## Line budget

About 500 lines, with `workflow/stages/specs.py` getting shorter.
