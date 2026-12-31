# Kiro prompts

Each numbered file is one Kiro session and one pull request. They follow the revised [architecture](../ARCHITECTURE.md) and replace the archived platform task list in [`docs/archive/kiro-specs/platform-v1/`](../archive/kiro-specs/platform-v1/).

## How to use

1. Start a **new** Kiro session.
2. Paste this, with the number changed:

   ```
   Read #[[file:docs/kiro/00-rules.md]] and #[[file:docs/kiro/01-one-spec-system.md]].
   Follow both. Start with step 1 and stop where the prompt says stop.
   ```
3. Do the "Try it yourself" part of the prompt by hand. If it does not work, do not merge.
4. Merge, tick the box below, then start the next one.

Go in the order of the table, one at a time. 02b is three pull requests.

## What it will look like

The screens are designed already: [`docs/design/`](../design/README.md). Look at them before prompt 05, and compare each result with them.

## Work order

| Done | Prompt | What you get | Needs |
|---|---|---|---|
| [x] | [01 One spec system](01-one-spec-system.md) | `run` results show up in `status` and `spec list` | – |
| [x] | [02 Remove the old pipeline](02-remove-old-pipeline.md) | about 1,500 fewer lines, one way to do each thing | 01 |
| [x] | [02b Only legacy languages](02b-legacy-only.md) | Python removed, JCL added, CI tests the real parsers | 02 |
| [x] | [02c Languages as plug-ins](02c-language-plugins.md) | a language is one folder; the core never changes for it | 02b |
| [x] | [02d Install into any agent](02d-install-everywhere.md) | one command connects Claude Code, Codex, Antigravity, Kiro, Cursor and Copilot | – |
| [x] | [03 Workflow events](03-workflow-events.md) | the multi-agent run reports live what it does | 02c |
| [x] | [04 Session engine](04-session-engine.md) | commands in, events out, no UI yet | 03 |
| [x] | [05 Terminal session](05-terminal-session.md) | `legacy-alchemy` opens an interactive session | 04 |
| [x] | [05b What did we miss?](05b-what-did-we-miss.md) | which code no rule mentions, without a model | 04 |
| [ ] | [16 Relate graph and SQLite history](16-relate-storage.md) | Relate owns code context; SQLite owns durable questions, decisions and modernization progress | 05b |
| [ ] | [09 Proof](09-proof.md) | evidence whether this beats plain Claude Code and Anthropic's modernization plugin ([prepared](../COMPARISON.md); the maintainer checks the answer keys and starts the runs) | 05b, 16A-B |
| [ ] | [15 Read COBOL properly](15-cobol-reading.md) | file reads and writes (done), datasets, copybooks, the open COBOL issues | 02c |
| [ ] | [14 Grammars and release](14-grammars-and-release.md) | installs in minutes, first PyPI release | 02c, 02d |
| [ ] | [06 Agents in the session](06-agents-in-the-session.md) | start, watch, stop and approve agents on screen | 05 |
| [ ] | [07 Talk to it](07-guide-chat.md) | ask questions in plain language, with cited answers | 05 |
| [ ] | [08 Cost and limits](08-cost-and-limits.md) | estimate before, spending during, hard limit | 06 |
| [ ] | [13 Any agent](13-any-agent.md) | Kiro and others can also write and review specs | 07 |
| | **Decision point: read the result of 09 before going on with 10 to 12** | | |
| [ ] | [10 Capabilities](10-capabilities.md) | specs grouped by business function | 09 |
| [ ] | [11 Design and plan](11-design-and-plan.md) | target architecture and approved tasks | 10 |
| [ ] | [12 Migrate and verify](12-migrate-and-verify.md) | one COBOL program becomes tested Java | 11 |

**The order changed on 2026-12-25.** Anthropic, Microsoft and AWS already lead from legacy code to new code. What they do not show is whether a spec is complete, cited and still current. So the completeness report and the proof come first, then what makes COBOL work well and easy to install, then the rest of the session. The numbers are names, not an order.

Prompts 10 to 12 are less detailed on purpose. What 09 teaches should change them, so review them first.
