# Kiro prompts

Paste one prompt per Kiro session. Start a new session for each, so the context stays small and credits last longer. Review and merge before the next one.

If credits are short, stop after a milestone, not in the middle of one. M0 and M1 matter most; everything later depends on them.

## Setup (add to every session)

```
Read #[[file:docs/ARCHITECTURE.md]] and .kiro/specs/platform-v1/.
Rules for this session:
- Do only the tasks I name. Create a branch for them.
- Write a failing test before the code where practical.
- Never regenerate a snapshot or expected file just to make a test pass. Explain the difference first.
- Do not add a dependency or an LLM SDK. Ask me.
- Finish with: pytest, ruff check src tests, mypy src. Show me the real output, including failures.
- If the architecture is wrong or unclear, stop and tell me. Do not work around it.
- Tick the task in tasks.md only when all of this is true. Do not push.
```

## 1. Foundation (tasks 1 to 4)

```
Do tasks 1, 2 and 4 from platform-v1, one commit each. Task 3 is a one-line change after CI passes.

Known on Windows with Python 3.12: 19 tests fail. Eight of those pass with PYTHONUTF8=1. These eight
fail even with UTF-8 mode and an LF checkout, so diagnose them individually:
- tests/parsers/test_project.py::test_unparsed_languages_are_reported_and_files_still_listed
- tests/test_expected_output.py: cli_ask_max_roles, cli_ask_multi_agent, cli_info,
  cli_search_function_name, cli_search_models, cli_status, mcp_status
For each one tell me whether the product or the test is wrong before you change it.
```

## 2. One model and one parser engine (tasks 5 and 6)

```
Do tasks 5 and 6. Show me core/model.py and wait for my approval before writing the parser.
It must represent a COBOL paragraph, a COPY, an EXEC SQL read and a PowerBuilder control event
without special cases. Do not delete parsing.py yet. Write a comparison script that runs the old and
new engines on the same files, and list every difference with a reason.
```

## 3. Resolver (task 7)

```
Do task 7. Today resolver.py ignores ParsedFile.references, so COBOL and PowerBuilder have no edges in
the graph. First write a failing test: a COBOL paragraph that PERFORMs another and CALLs a second program
must produce both edges.
Keep the T5 rules and reason codes for Python unchanged; its tests must pass unmodified.
For COBOL: PERFORM resolves inside the program, CALL 'LITERAL' across the project, CALL through a
variable only when the variable has one constant VALUE and is never reassigned; otherwise it is
heuristic or unresolved. Add a mutation check for each new rule.
```

## 4. Store and queries (tasks 8 to 11)

```
Do tasks 8, 9, 10 and 11 as separate commits. SQLite is the only source of truth.
In task 9 test a process killed before commit and one killed after commit.
In task 10 expected output will change. List every changed file and the reason before updating it.
```

## 5. Remove the old stack and measure (tasks 12 and 13)

```
Do tasks 12 and 13. Before deleting each old module, show that nothing imports it.
In the benchmark, report measured numbers only, with the machine, commit and command.
```

## 6. Hosts (tasks 14 to 18)

```
Do tasks 14, 15, 17 and 18. Then do task 16 one host at a time: open the vendor's current docs, quote
the config path and format to me, then implement. Test against existing config files that contain other
servers, comments or invalid JSON. No user data may be lost.
```

## 7. MCP conventions and release preparation (tasks 19, 19a and 20)

```
Do tasks 19 and 19a, then prepare task 20 but do not publish. Build the wheel, install it in a clean
environment, and run init, analyze and ask on a COBOL sample. Show me the transcript.
```

## 8. Work queue (tasks 21 and 22)

```
Do tasks 21 and 22. This is the core of multi-agent coordination, so test it with real processes:
simultaneous claims, a worker killed while holding a lease, a late submission with an expired lease,
and an invalid payload. Show me the state transition table before you write code.
```

## 9. Specs and review agents (tasks 23 to 26)

```
Do tasks 23 to 26 as separate commits. The Reviewer must receive the spec and source but not the
Analyst's notes. The end-to-end test uses a scripted agent and must not need a model.
```

## 10. Capabilities and target design (tasks 27 and 28)

```
Do tasks 27 and 28 as separate commits. First run M3 on a COBOL sample and show me the accepted module
specs, so the capability format is based on real rules. Then:
- A capability groups rule ids. It may not contain a rule that has no citation.
- coverage lists every accepted rule that is neither assigned nor excluded with a reason.
- L1 and L2 text must not name a target language or framework; L3 is where they first appear.
- The Architect asks me for constraints (stack, hosting, data, team) instead of assuming them.
```

## 11. Plan, approvals and export (tasks 29 to 31)

```
Do tasks 29, 30 and 31 as separate commits.
- Order tasks by the graph, and group call cycles into one task.
- Each task has scope (allowed files), rule ids, dependencies and acceptance checks.
- approve and reject exist only in the CLI. Add a test that no MCP tool can approve anything.
- A plan cannot be approved while coverage has unassigned rules.
- Export to .kiro/specs/<name>/ and show me one exported spec opened in Kiro. Importing an export into
  an empty database must restore the same rules, ids and approvals.
```

## 12. Migrator and Verifier (tasks 32 and 33)

```
Do tasks 32 and 33. Test that these are refused: a task that is not approved, a diff outside the
task's scope, and marking a task done without a passing Verifier run.
The Verifier records only the level it has evidence for (V1 to V3) and says why it went no higher.
Never run destructive git commands. Work on a branch per task.
```

## 13. Case study (task 34)

```
Do task 34 with one public COBOL program whose licence allows it; show me the licence first.
Run the whole workflow and stop at each human gate for my approval. Write docs/CASE_STUDY.md with the
rules, the trace from legacy lines to new tests, the evidence level reached, and what went wrong.
Report real results only, including failures.
```

## When a session goes wrong

```
Stop. Show git status and the diff, say which task you are on, what works, what fails with the real
output, and what you are unsure about. Do not fix anything until I reply.
```
