# 12. Migrate and verify

**Review this prompt against the results of 09 to 11 before using it.**

**Goal.** One COBOL program becomes Java that builds and passes tests, with every test traceable to a legacy line. One program, end to end, before anything is made general.

## Steps

1. **Write down what the agent may do, and stop for my approval.** This is the first agent that writes files and runs commands. Include: the worktree, allowed tools and commands, network access, time and cost limits, and what is blocked.
2. Migrator: works on one approved task, in its own git worktree of the **target** repository. The legacy source is read-only for it.
3. Code checks after it finishes: only files in the task's scope changed, it builds, lint passes. A change outside the scope fails the task.
   Use the target language's own tools for this (Maven or Gradle, its formatter, its test runner).
4. Verifier: a different agent run, which did not see the Migrator's reasoning. It writes tests from the rules and their citations, not from the new code. A failed test goes back to the Migrator with the output, twice at most, then to the user.
5. The result states its evidence level (V1 to V4, section 8). Never claim more than was run.
6. Gate: the diff, the tests per rule, the evidence level. After acceptance the branch stays for the user to merge. **We never merge or push.**
7. `/trace <rule>`: legacy lines, rule, capability, task, new files, tests.

## Take care

- COBOL arithmetic: packed decimals, truncation, rounding, size errors, sign, and the order of characters in comparisons. Give the Verifier a checklist for these. They are where such conversions go wrong without anyone noticing.
- A test that passes with the rule removed proves nothing. Check a few by breaking the code on purpose.
- Clean up worktrees after a crash, but never delete one with changes that were not committed.

## Try it yourself

The maintainer migrates one program from the sample in 09 and reads the whole diff. Publish it as a case study, including what went wrong.
