# Tasks: platform-v1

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
- [ ] 3. Require CI on all three systems: remove `continue-on-error` from `.github/workflows/ci.yml`
- [x] 4. Make `install` safe: refuse to overwrite an unparseable `mcp.json`; handle spaces in the interpreter path; find `legacy-alchemy-mcp.exe`; remove the committed `/home/gokul/...` path from `.kiro/settings/mcp.json`
  - _Requirements: 4.1, 4.2, 4.5_

## M1 One core

- [ ] 5. Create `core/model.py`: extend the `parsers/base.py` types to open unit kinds, includes, data access and call scope. Round-trip tests.
- [ ] 6. `QueryDrivenParser` on the new model, with COBOL and PowerBuilder conformance fixtures. Compare its facts with `parsing.py` on the same files and explain every difference.
  - _Requirements: 2.1, 2.2, 2.3_
- [ ] 7. Resolver strategies: move the Python resolver behind a strategy interface; add COBOL (`PERFORM`, `CALL`, `COPY`) and PowerBuilder (ancestors, events). Extend the mutation check.
  - _Requirements: 2.4_
- [ ] 8. Migration 0004: `data_stores` and `ACCESSES`/`INCLUDES` edges
- [ ] 9. `services/indexing.py`: incremental, single-transaction indexing into `store/`, with kill-the-process tests
  - _Requirements: 2.5, 2.6_
- [ ] 10. `services/query.py`: search, callers, callees, impact and path from SQLite; switch `ask`, `search`, `status`, lenses and MCP reads to it
  - _Requirements: 3.1, 3.2_
- [ ] 11. Reduce relate to an export behind `la_graph_cypher`, rebuilt when its generation is behind
- [ ] 12. Delete `parsing.py`, `resolver.py`, `graph/legacy.py` and `state.py`. Add the import-direction test. Correct catalog statuses for languages without queries.
- [ ] 13. Benchmark on a public repository of at least 50,000 lines; record results and budgets in `docs/BENCHMARKS.md`

## M2 Any agent

- [ ] 14. Host adapter interface, shared change writer, Kiro adapter, `--dry-run`, `uninstall`
  - _Requirements: 4.1 to 4.5_
- [ ] 15. Claude Code and generic adapters
- [ ] 16. Cursor, Codex and VS Code adapters. Confirm each format in the vendor's current documentation first and link it in the code.
- [ ] 17. `init` flow: source root, language detection, host detection and selection
- [ ] 18. `doctor`: interpreter, grammars, database, host configuration, MCP handshake
- [ ] 19. MCP conventions: paging, budgets, read-only marks, structured errors, secret masking
  - _Requirements: 3.3_
- [ ] 19a. Prebuilt grammar wheels for COBOL and PowerBuilder, built in CI per platform, so users need neither Node nor a compile step
- [ ] 20. Publish 0.2 to PyPI through trusted publishing, after the maintainer approves

## M3 Specs

- [ ] 21. `core/contracts.py`, `core/states.py`, migration 0005 (`specs`, `spec_rules`, `rule_citations`, `work_items`, `events`, `reviews`)
- [ ] 22. Work queue service and `la_work_*` tools, with multi-process claim, expiry and late-submission tests
  - _Requirements: 6.1 to 6.3, 6.5_
- [ ] 23. Rule ids and the structured spec format; convert existing specs
  - _Requirements: 5.1_
- [ ] 24. Staleness and `coverage`
  - _Requirements: 5.2_
- [ ] 25. Orchestrator, Analyst and Reviewer prompts, rendered per host
  - _Requirements: 6.4_
- [ ] 26. Scripted-agent end-to-end test for the M3 exit test

## M4 Capabilities and plan

- [ ] 27. Capability specs and the Domain agent
  - _Requirements: 5.4_
- [ ] 28. Target design and the Architect agent
- [ ] 29. Task plan and the Planner agent, ordered by the graph
- [ ] 30. `review`, `approve`, `reject`, `trace`
  - _Requirements: 5.3, 6.6_
- [ ] 31. Export to Kiro specs and Markdown; `spec import`

## M5 Migration

- [ ] 32. Migrator contract and scope check
  - _Requirements: 7.1, 7.2_
- [ ] 33. Verifier, evidence levels V1 to V3
  - _Requirements: 7.3_
- [ ] 34. Published case study: one COBOL program, end to end
