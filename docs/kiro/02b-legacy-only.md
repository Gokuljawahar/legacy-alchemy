# 02b. Only legacy languages

**Goal.** The product parses legacy code and nothing else. Python support goes, and CI starts to test the parsers that matter.

## Why CI comes first

CI builds no grammar today. It skips the COBOL and PowerBuilder conformance tests, and Python is the only language it really parses. Removing Python first would leave the parsers untested.

## Part A: CI tests the real parsers (own pull request)

1. Build the COBOL and PowerBuilder grammars in CI on all three systems. Cache them by system and the hash of `catalog.toml`; `.github/workflows/large-codebases.yml` already does this for Linux. The COBOL parser takes over 20 minutes and several GB of memory to generate. That output is the same on every system, so generate it once and share it, if this holds when you check it.
2. On `main` and on pull requests from this repository and from forks, a language that has a query file and is skipped must fail the run.
3. Prove it: break one line in `cobol.scm` on a test branch and show me the failing run. **Stop here** until part A is merged.

## Part B: remove Python as a source language

1. List what exists only for Python. Expected: `parsers/languages/python.py`, `graph/resolver/python.py`, `imports.py`, `calls.py`, `targets.py`, the module index in `index.py`, the import part of `services/query.py`, and `la_graph_import_chain`. For shared parts, say what COBOL or PowerBuilder uses. **Stop and show me.**
2. Replace the samples in the tests:
   - Tests that need "some module", such as those for the workflow, store, session and CLI, use a very small line-based test language, registered from `tests/`. It keeps them fast and independent of grammars. It never ships in `src/`.
   - Tests about parsing, resolving and queries use COBOL and PowerBuilder.
3. For each removed test, say which rule it checked, and where the same rule is now checked for COBOL or PowerBuilder, or that only Python had it. Rules such as "never pick between equally good candidates" must stay tested.
4. Delete the Python code. Leave tables and migrations as they are.
5. Reduce `catalog.toml` to tiers 1 to 3 of section 1 of the architecture. Move what is known about the others (grammar, licence, error rate) to `docs/LANGUAGES.md`, so a contributor can start there.
6. Update `README.md`, `CONTRIBUTING.md`, the add-language skill and the steering file.

## Part C: JCL (own pull request)

Use `.agents/skills/add-language/SKILL.md`. The grammar is in the catalog. Extract jobs, steps, the program each step runs, procedures, and datasets with read or write. `EXEC PGM=X` becomes a call to the COBOL program X. After this, "which job runs this program?" has an answer.

## Take care

- Existing projects that indexed Python files must still open. After the next index those files are gone; say so in the output.
- `tests/graph/mutation_check.py` and the accuracy tests are valuable. Move them to COBOL and PowerBuilder; do not drop them.
- Pull requests #43 and #44 add languages. Tell me before you merge anything that breaks them.

## Line budget

Part B: at least 1,000 fewer lines in `src/`. Part C: a query, fixtures and few or no lines of Python.

## Try it yourself

`legacy-alchemy index` on a folder with `.cbl`, `.cpy`, `.jcl` and `.py` files. The Python files are not indexed and the output says that they are not a legacy language. `legacy-alchemy status` shows the rest.
