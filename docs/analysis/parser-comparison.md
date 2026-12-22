# Old engine vs QueryDrivenParser (platform-v1 task 6)

Task 12 deleted `parsing.py` and with it the script; this page keeps the results.

`scripts/compare_parsers.py` ran `parsing.py` and `QueryDrivenParser` on the
same files. It maps the new facts back into the old shape by undoing each
change made on purpose, then diffs. Anything left is printed as UNEXPLAINED and
fails the script.

## Results

| Input | Files | Unexplained differences |
|---|---|---|
| `tests/parsers/fixtures/cobol`, `.../powerbuilder` | 4 | 0 |
| AWS CardDemo (`aws-samples/aws-mainframe-modernization-carddemo`, shallow clone, `*.cbl`) | 44 | 0 |
| `tests/test_powerbuilder.py` `WINDOW` sample | 1 | 0 |

Run on Windows, Python 3.14, grammars at the catalog's pinned commits.

## Differences by design

| Change | Reason |
|---|---|
| A `module` unit per file, qualified name = the file's path | One file-level unit, as Python has. References outside any unit belong to it (old: caller `None`). The path cannot collide with a COBOL or PowerBuilder name. |
| `module_names` dropped | The program or object unit already carries the name. |
| Qualifier split out | Old targets were `QUALIFIER.NAME`. Now `callee_text`/`DataStore.name` is the name, and `CallSite.qualifier` (`super`, `parent`, an object) or `DataStore.qualifier` (SQL schema) holds the rest. |
| `inherit` becomes `Unit.bases` | Same field as Python classes. |
| Variables kept | The old engine replaced `CALL WS-PGM` and `DATASET(WS-FILE)` by the variable's `VALUE` inside the parser. The new one reports the variable (`form: "variable"`) plus a `ValueBinding`; the resolver decides (task 7) and must also check that the variable is never reassigned. 88 occurrences in CardDemo. |
| `ValueBinding` facts | New output; the old engine used constants internally. |
| `#2` for a redefinition | ARCHITECTURE.md section 4. The old engine emitted one qualname twice (1 case in CardDemo). |
| Syntax errors as diagnostics | Old `error_nodes`/`error_lines` counts become one error `Diagnostic` per outermost ERROR or MISSING node, capped at 20 per file plus a summary. Any error marks the file partial (R2.3). 16 CardDemo files are partial. |

## Query change

`cobol.scm` marks a target written as a data name with a second capture,
`@variable`, using one alternation per pattern:
`[(string_literal) @name (WORD) @name @variable (numeric_name) @name @variable]`.
The old engine ignores the extra capture, so its output is unchanged. A CICS
option value of `number_literal` or `length_of_expression` no longer matches;
neither can name a dataset, queue, screen or program.
