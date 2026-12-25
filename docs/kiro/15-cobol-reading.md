# 15. Read COBOL properly

**Goal.** Batch COBOL is what most customers have, and today the graph misses what it mainly does: reading and writing files.

One pull request per part, in this order. Use `.agents/skills/add-language/SKILL.md`.

## A. Files (done on 2026-12-25)

`READ`, `WRITE`, `REWRITE` and `DELETE` on files declared with `SELECT` are `ACCESSES` edges now. Results and limits: `docs/LARGE_CODEBASES.md`.

## A2. From the file to the dataset

- The `ASSIGN` name is the DD name. In a step that runs the program, `//ACCTFILE DD DSN=...` says which dataset it is. The JCL query records the dataset but not the DD name. With it, programs that share a dataset are connected.
- `/impact` follows calls and includes only, for SQL and CICS too. Let it answer "who else uses this table, file or dataset?".
- `START` needs a change in the grammar. `SORT ... USING` and `GIVING` need one too, or they stay unrecorded.

## B. Copybooks

Parse them, so that records, `FD` entries and paragraphs in them are known.

## C. Open issues

#29 to #34: free format, loops recorded as calls, `partial-module`, and four constructs the grammar does not know.

## Done when

- `docs/LARGE_CODEBASES.md` has new numbers for CardDemo, Bank-of-Z and GnuCOBOL, measured the same way as before.
- 50 connections picked at random are checked by hand, with the errors listed.
