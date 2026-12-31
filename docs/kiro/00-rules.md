# Rules for every session

Read `AGENTS.md`, then sections 2, 3 and 8 to 10 of `docs/ARCHITECTURE.md`. Then follow the prompt.

## The product in five lines

1. Parsers turn legacy code into facts and relationships in Relate. No model is involved.
2. SQLite records questions, runs, decisions, approvals, costs and work status, with the Relate generation used.
3. A LangGraph workflow gives work to coding agents, checks their output and stops for the user.
4. A session engine takes commands and emits events. It knows no UI.
5. The terminal session, scripted commands and MCP server show the same Relate graph and SQLite history. They hold no logic.

## Work

- `git fetch`, then branch from the latest `origin/main`. One prompt, one branch, one draft pull request.
- **Show me a short plan first**: the files you will change, add and delete. Wait for my OK.
- Before writing code, find what already does it. Name it in the plan. Extend it instead of adding a second one.
- Write the failing test first, and show me that it fails for the right reason.
- Do only what the prompt says. Put other ideas in the pull request under "Not done".
- If the prompt or the architecture does not match the code, stop and tell me. Do not work around it.

## Do not reinvent

Before you write anything general (a parser, client, protocol, queue, widget, diff, retry, cache), search the internet and PyPI for a maintained library. In the plan, show a short table: name, licence, last release, Windows support, and why you use it or not. Section 12 of the architecture lists what we already checked.

- Allowed licences for dependencies: MIT, BSD, ISC, Apache-2.0. Copy no code from GPL or AGPL projects.
- A new dependency needs my OK. Code we do not have to maintain is usually worth it.
- We write only what nobody else has: legacy language queries, their resolvers, traceable rules, and the workflow around them.

## Only legacy languages

Python, Java and .NET are never source languages. Do not add support, samples or tests for them as input.

## Keep it small

This project has too much code for what it does. So:

- The program is a small kernel with four kinds of plug-ins: languages, agents, lenses, stages (section 3). Use those interfaces. Everywhere else: no new base class, protocol, registry, factory, manager or config option unless two real callers need it in this same pull request.
- The kernel never names a plug-in, for example with `if language == "cobol"`.
- No code "for later". The next prompt will add what it needs.
- No wrapper that only passes its arguments on.
- Stay near the line budget in the prompt (source lines, without tests). If you need much more, stop and tell me why.
- When something is replaced, delete the old one in the same pull request.
- Docstrings say what the reader cannot see. Do not retell the history of tasks.

## Quality of what the user sees

- `docs/design/README.md` decides how everything looks and reads: screens, printed output and error messages.
- For every change to a screen, export pictures at 110 by 28 and at 80 by 24, dark and light, and put them in the pull request next to the ones in `docs/design/screens/`. Name every difference.
- "It works" is not enough. If it looks worse than the design, it is not finished.

## Tests

- Never weaken, skip or delete a test to make the suite pass. If a prompt removes a feature, list each test that goes with it and why.
- Never regenerate a snapshot or expected file without first telling me what changed and why.
- Tests use `FakeRunner` or `tests/workflow/stand_in_claude.py`. **Never start a real agent**, it costs money. If a check needs one, write the exact command and let me run it.

## Finish

Run these and show me the real output, including failures:

```
ruff check src tests
ruff format --check src tests
mypy src
pytest
```

Then: line count of `src/` before and after, what you did not do, and the "Try it yourself" steps with what you saw. Show me the pull request text before you post it. Do not merge.
