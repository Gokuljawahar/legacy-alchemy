---
name: add-language
description: Add or improve support for a legacy language such as PL/SQL, VB6, JCL, RPG or PL/I by writing a tree-sitter query and fixtures. Use for language issues and missing or wrong parsing results.
---

# Add or improve a language

A language needs a catalog entry, a query file and fixtures. It should not need new Python.

1. **Catalog.** Look in `src/legacy_alchemy/languages/catalog.toml`. It lists only tiers 1 to 3 of section 1 of `docs/ARCHITECTURE.md`. For another legacy language, start from `docs/LANGUAGES.md`, which keeps the grammars, licences and error rates found so far, and agree in an issue before adding it back. Python, Java and C# are not legacy languages; never add them. A new grammar needs a permissive licence (MIT, BSD, ISC or Apache-2.0) and a pinned commit.
2. **Build it.** `legacy-alchemy grammars build <language>`. Some grammars must be generated first, which needs Node, several GB of memory and possibly 20 minutes or more. Do not kill it early.
3. **Write a sample.** Small, synthetic and realistic. Never copy proprietary code. Include a definition, a nested definition, a local call, a call to another program, an include if the language has one, and a data read and write.
4. **List the expected facts by hand, from the sample, before writing the query.** Otherwise the test only records whatever the query happens to return.
5. **Inspect the syntax tree** of the sample to learn the real node names. Do not guess them. `node-types.json` is saved next to the built grammar.
6. **Write** `src/legacy_alchemy/languages/queries/<language>.scm`. Capture names are documented at the top of `src/legacy_alchemy/parsing.py`, or in `src/legacy_alchemy/parsers/query_driven.py` if that file exists. `cobol.scm` and `powerbuilder.scm` are examples.
7. **Test.** If `query_driven.py` exists, add `basic.<ext>` and `basic.expected.json` under `tests/parsers/fixtures/<language>/`, plus a file with a syntax error; the conformance suite finds them. Otherwise follow `tests/test_powerbuilder.py`.
8. Compare the output with your list from step 4. Explain every difference. Do not edit the expected facts to match a wrong result.
9. State known gaps in the pull request. Leave the catalog status `experimental` unless it was measured on a real application.
