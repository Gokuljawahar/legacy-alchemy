---
name: add-language
description: Add or improve support for a legacy language such as PL/SQL, VB6, JCL, RPG or PL/I by writing a tree-sitter query and fixtures. Use for language issues and missing or wrong parsing results.
---

# Add or improve a language

A language is one folder, `src/legacy_alchemy/languages/<id>/`; copy `jcl/`. It holds `language.toml` (settings, grammar pinned to a commit), `query.scm`, an optional `resolver.py` with a class `Resolver`, and `fixtures/`. Nothing else changes.

1. Only tiers 1 to 3 of `docs/ARCHITECTURE.md` section 1 get a folder; for others, start from `docs/LANGUAGES.md` and an issue. Never Python, Java or C#. Grammar licence: MIT, BSD, ISC or Apache-2.0.
2. `legacy-alchemy grammars build <id>`. Generating can take 20+ minutes and several GB; do not stop it.
3. Write a small sample of your own (never proprietary code) as `fixtures/basic.<ext>`, plus `fixtures/syntax_error.<ext>`.
4. **List the expected facts by hand before writing the query.**
5. Take node names from `node-types.json` next to the built grammar; do not guess. Capture names are at the top of `parsers/query_driven.py`.
6. `UPDATE_SNAPSHOTS=1 pytest tests/parsers --no-cov`, then compare the `.expected.json` files with your list and explain every difference.
7. In your own package, name the folder's package in the entry point group `legacy_alchemy.languages`.
8. State known gaps in the pull request; keep `status = "experimental"` until measured on a real application.
