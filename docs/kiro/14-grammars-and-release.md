# 14. Grammars and first release

**Goal.** A stranger installs it and gets a correct answer about COBOL code in five minutes. Today, building the COBOL grammar takes over 20 minutes and about 6 GB of memory.

## Steps

1. **First, make CI test the parsers.** Today CI builds no grammar, so the COBOL and PowerBuilder conformance tests are skipped, and a broken query would pass. Build the grammars in CI and cache them by the hash of `catalog.toml`; `.github/workflows/large-codebases.yml` already does this. A run in which a language with a query file was skipped must fail.
2. Build wheels with the compiled COBOL and PowerBuilder grammars for Windows, macOS and Linux from the pinned commits. Include each grammar's licence. Show me the plan for package names and the build before writing it. **Stop.**
3. Use the wheel when it is installed; otherwise build locally as today.
4. `legacy-alchemy doctor`: Python, grammars, coding agent found and signed in, project state. Each problem with its fix. It does not start an agent.
5. Prepare PyPI publishing with trusted publishing. **The maintainer publishes, not you.**
6. Test the installation from the built package on a clean machine for each system in CI: install, `init`, `index`, one query.

## Open contributor pull requests

#43 (PL/SQL) and #44 (VB6) wait for fixes from their author. With step 1 done, CI checks them properly. Do not take over their work without asking.

## Line budget

About 200 lines in `src/`, the rest in CI.
