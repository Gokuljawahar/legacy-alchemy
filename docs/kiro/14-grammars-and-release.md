# 14. Grammars and first release

**Goal.** A stranger installs it and gets a correct answer about COBOL code in five minutes. Today, building the COBOL grammar takes over 20 minutes and about 6 GB of memory.

## Steps

1. Settle the licences. The PowerBuilder and VB6 grammars declare MIT in `package.json` but include no licence file (checked 2026-12-24), and MIT asks us to pass on its text and copyright line. Draft a friendly issue asking each author to add the file. I send it. Ship no compiled copy of these two before that.
2. Build wheels with the compiled COBOL and PowerBuilder grammars for Windows, macOS and Linux from the pinned commits. Include each grammar's licence. Show me the plan for package names and the build before writing it. **Stop.**
3. Use the wheel when it is installed; otherwise build locally as today.
4. `legacy-alchemy doctor`: Python, grammars, coding agent found and signed in, project state. Each problem with its fix. It does not start an agent.
5. Write down how users connect each agent, and with which kind of account. The maintainer first asks Anthropic whether starting the user's own Claude Code from this tool is allowed with a subscription; until then the README names the API key.
6. Prepare PyPI publishing with trusted publishing. **The maintainer publishes, not you.**
7. Test the installation from the built package on a clean machine for each system in CI: install, `init`, `index`, one query.
8. Find a project by its `.legacy-alchemy` folder, not by its path. Today a project folder that was moved, renamed or copied says "Nothing is indexed yet", although its index and specs are still inside it. The specs cost money, so nobody should lose them that way.

## Open contributor pull requests

#43 (PL/SQL) and #44 (VB6) wait for fixes from their author. Since prompt 02b, CI checks them properly. Do not take over their work without asking.

## Line budget

About 200 lines in `src/`, the rest in CI.
