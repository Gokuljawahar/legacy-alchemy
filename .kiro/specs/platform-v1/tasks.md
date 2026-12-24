# Tasks: platform-v1

> **Superseded on 2026-12-24.** Finished tasks are kept as a record. The open ones are replaced by the prompts in `docs/kiro/`. Do not start them from here.

One task per branch and pull request. **Done** means: tests written first where practical; `pytest`, `ruff check src tests` and `mypy src` pass; docs updated; no new dependency without approval.

## M0 Foundation

- [x] 1. Make the test suite pass on Windows
  - Pass `encoding="utf-8"` to every `read_text`/`write_text` in `src/`, and add a guard test. Use `newline="\n"` for generated files.
  - `init`: do not crash when the target is on a different drive from the current directory.
  - Add `.gitattributes` with `* text=auto eol=lf`, and mark `.db` fixtures binary (hash-based golden tests depend on LF).
  - Eight tests (listed in `docs/KIRO_PROMPTS.md`, prompt 1) still fail with UTF-8 mode and an LF checkout. Find the cause of each. Do not regenerate expected files to hide a difference.
  - _Requirements: 1.1, 1.2_
- [x] 2. Correct the `mcp` dependency
  - The server does not import on `mcp` 1.30 although `>=1.0` is declared. On 2.4.0 the tool-schema snapshot differs. Choose a supported range and make the snapshot insensitive to cosmetic schema fields.
- [x] 3. Require CI on all three systems: remove `continue-on-error` from `.github/workflows/ci.yml`
- [x] 4. Make `install` safe: refuse to overwrite an unparseable `mcp.json`; handle spaces in the interpreter path; find `legacy-alchemy-mcp.exe`; remove the committed `/home/gokul/...` path from `.kiro/settings/mcp.json`
  - _Requirements: 4.1, 4.2, 4.5_

## M1 One core

- [x] 5. Create `core/model.py`: extend the `parsers/base.py` types to open unit kinds, includes, data access and call scope. Round-trip tests.
- [x] 6. `QueryDrivenParser` on the new model, with COBOL and PowerBuilder conformance fixtures. Compare its facts with `parsing.py` on the same files and explain every difference.
  - _Requirements: 2.1, 2.2, 2.3_
- [x] 7. Resolver strategies: move the Python resolver behind a strategy interface; add COBOL (`PERFORM`, `CALL`, `COPY`) and PowerBuilder (ancestors, events). Extend the mutation check.
  - _Requirements: 2.4_
- [x] 8. Migration 0004: `data_stores` and `ACCESSES`/`INCLUDES` edges
- [x] 9. `services/indexing.py`: incremental, single-transaction indexing into `store/`, with kill-the-process tests
  - _Requirements: 2.5, 2.6_
- [x] 10. `services/query.py`: search, callers, callees, impact and path from SQLite; switch `ask`, `search`, `status`, lenses and MCP reads to it
  - _Requirements: 3.1, 3.2_
- [x] 11. Reduce relate to an export behind `la_graph_cypher`, rebuilt when its generation is behind
- [x] 12. Delete `parsing.py`, `resolver.py`, `graph/legacy.py` and `state.py`. Add the import-direction test. Correct catalog statuses for languages without queries.
- [x] 13. Benchmark on a public repository of at least 50,000 lines; record results and budgets in `docs/BENCHMARKS.md`
- [ ] 13a. Large-codebase test, as described in `docs/LARGE_CODEBASES.md`: a script that downloads the pinned projects, indexes them and reports parsing, connections, time and memory; a hand-checked accuracy sample; a weekly CI run
  - _Requirements: 2.1 to 2.5_
- [ ] 13b. Fix the compiler-options line (`CBL`, `PROCESS`) that leaves every Bank-of-Z program partly parsed, starting from a small fixture of our own. Open one issue for each other cause found in 13a.
  - _Requirements: 2.1, 2.2_

## M2 Controlled multi-agent specs

- [x] 14. Reuse clean-up: NetworkX for ordering and cycles, sqlglot for embedded SQL (rewrite host variables, exclude `INTO` targets), prompts instead of the Python role agents. Show what is deleted before deleting it.
- [x] 15. Pydantic contracts for Analyst and Reviewer; migration 0006 for `specs`, `spec_rules`, `rule_citations`, `reviews`, `run_costs`
  - _Requirements: 5.1, 6.4_
- [x] 16. Runner interface with a fake runner and a Claude Code runner: output schema, limits, usage, least access
  - _Requirements: 6.8, 8.3_
- [x] 17. LangGraph workflow: waves, Analyst, validation, Reviewer, retries, `needs_human`. Test with the fake runner, including a killed process.
  - _Requirements: 6.1 to 6.6_
- [ ] 18. `estimate`, `cost` and `--max-cost`
  - _Requirements: 8.2 to 8.4_
- [ ] 19. `impact`
  - _Requirements: 8.5_
- [ ] 20. `status`, `run --watch`, approvals through interrupts, decision log
  - _Requirements: 6.7, 8.1, 8.6_
- [ ] 21. Kiro runner

## M3 Proof

- [ ] 22. Rule ids, staleness and `coverage`
  - _Requirements: 5.1, 5.2_
- [ ] 23. Comparison on a public COBOL sample, with the rules listed by hand beforehand. Same model for both sides, at least three runs each. Publish the method and all results in `docs/COMPARISON.md`.

## M4 Any agent

- [ ] 24. Prebuilt grammar wheels for COBOL and PowerBuilder; use `tree-sitter-language-pack` for other languages where it passes our fixtures
- [ ] 25. Host adapters for Kiro and Claude Code, shared change writer, `--dry-run`, `uninstall`
  - _Requirements: 4.1 to 4.5_
- [ ] 26. Codex runner; Cursor, Codex and VS Code adapters. Confirm each format in the vendor's current documentation first.
- [ ] 27. `init` flow and `doctor`
- [ ] 28. MCP conventions: paging, budgets, read-only marks, structured errors, secret masking
  - _Requirements: 3.3_
- [ ] 29. Publish 0.2 to PyPI through trusted publishing, after the maintainer approves

## M5 Capabilities and plan

- [ ] 30. Capability specs and the Domain agent
  - _Requirements: 5.4_
- [ ] 31. Target design and the Architect agent
- [ ] 32. Task plan and the Planner agent; `impact --plan`
- [ ] 33. `review`, `approve`, `reject`, `trace`
  - _Requirements: 5.3_
- [ ] 34. Export to Kiro specs and Markdown; `spec import`

## M6 Migration

- [ ] 35. Migrator in a git worktree per task, with scope check
  - _Requirements: 7.1, 7.2_
- [ ] 36. Verifier, evidence levels V1 to V3, GnuCOBOL where it applies
  - _Requirements: 7.3_
- [ ] 37. Published case study: one COBOL program to Java, end to end
