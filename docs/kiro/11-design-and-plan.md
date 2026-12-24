# 11. Design and plan

**Review this prompt against the results of 09 and 10 before using it.**

**Goal.** From approved capabilities to an approved target design and a list of tasks. This is the first place where the target language appears.

## Steps

1. `/design` asks the user first: target language and framework, database, what must not change, what is out of scope. The answers are saved and given to the Architect.
2. Architect stage: components, data model with a mapping from each legacy data store, interfaces, and for each decision the alternatives and the reason. Every capability is placed in a component or marked as not moved. Reviewer, then gate.
3. Planner stage: tasks in dependency order. Each names its capability, rule ids, the files it may write, and how it is accepted. Use the existing `mod_tasks` and `task_deps` tables.
4. Code checks: no cycles, every rule covered by a task, no two tasks that can run together write the same file.
5. The first task is always a thin path through one capability, from input to stored data, so that the design is tested early.
6. Gates: the design as a whole, then each task. `spec export --format kiro` writes `.kiro/specs/<capability>/`.

## Take care

- The Architect must not invent requirements. What it needs but does not know goes into open questions, which the user answers before approval.
- When the design changes after approval, tasks that depend on it go back to `proposed`.

## Line budget

About 600 lines for both stages. They reuse what prompt 10 extracted.
