# 15. Read COBOL properly

**Goal.** Batch COBOL is what most customers have, and today the graph misses what it mainly does: reading and writing files.

One pull request per part, in this order. Use `.agents/skills/add-language/SKILL.md`.

## A. Files

`READ`, `WRITE`, `REWRITE`, `DELETE`, `START` and `OPEN` on files declared with `SELECT` give no `ACCESSES` edge. Only CICS and SQL do. Found on 2026-12-25 with `/gaps`: a text search over CardDemo's programs finds 149 `READ`, `WRITE` and `REWRITE` statements outside `EXEC` blocks, in 12 programs, and the graph has none of them. In `CBTRN02C.cbl`, the paragraph that updates the account balance is not known to write anything, so `/impact` misses it too.

- `WRITE` and `REWRITE` name a **record**, not a file. The record belongs to the `FD` above it, and the `FD` to a `SELECT`. When the record is in a copybook that is not parsed, the file is unresolved, not guessed.
- The `ASSIGN` name leads to the JCL `DD` statement and so to the dataset. Check what the JCL resolver already gives before adding anything.
- Compare with a plain text search over the public samples and report both numbers.

## B. Copybooks

Parse them, so that records, `FD` entries and paragraphs in them are known.

## C. Open issues

#29 to #34: free format, loops recorded as calls, `partial-module`, and four constructs the grammar does not know.

## Done when

- `docs/LARGE_CODEBASES.md` has new numbers for CardDemo, Bank-of-Z and GnuCOBOL, measured the same way as before.
- 50 connections picked at random are checked by hand, with the errors listed.
