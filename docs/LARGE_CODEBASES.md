# Testing on large codebases

Small fixtures show that a rule works. Large, real projects show which rules are missing. This test measures whether the graph is **right and complete** on code we did not write. Speed budgets are in task 13.

## Projects

Lines are counted in COBOL, copybook, JCL, PL/I and PowerBuilder source files only.

| Project | Language | Files | Lines | Licence | Commit |
|---|---|---|---|---|---|
| [PFC 2025](https://github.com/OpenSourcePFCLibraries/2025-Solution) | PowerBuilder | 905 | 364,308 | MIT | `aebc16b` |
| [GnuCOBOL contributions](https://github.com/OCamlPro/gnucobol-contrib) | COBOL | 793 | 276,412 | differs per program | `14cccb4` |
| [CardDemo](https://github.com/aws-samples/aws-mainframe-modernization-carddemo) | COBOL with CICS, SQL, IMS and JCL | 161 | 44,210 | Apache-2.0 | `59cc6c2` |
| [Bank-of-Z](https://github.com/IBM/Bank-of-Z) | COBOL with CICS and SQL, PL/I | 146 | 38,694 | Apache-2.0 | `d61b8b9` |

The two large projects test scale. The two smaller ones are closest to what companies run on a mainframe.

**The code is downloaded for the test and never committed.** Do not copy parts of it into fixtures; write a small example of our own that shows the same problem. Nothing in these projects is built or run.

## First measurement

2026-12-22, commit `ba1f2f1`, Windows 11, one run each, four runs at the same time, so the times are rough.

| Project | Time | Main-language files fully parsed | Calls connected |
|---|---|---|---|
| PFC 2025 | 29 s | 738 of 755 | 7,336 of 32,499 |
| GnuCOBOL contributions | 50 s | **27 of 586** | 1,375 of 5,441 |
| CardDemo | 5 s | 28 of 44 | 1,473 of 1,598 |
| Bank-of-Z | 7 s | **0 of 45** | 970 of 1,478 |

"Connected" means exact or heuristic. It does not show that the connection is correct; nobody has checked that yet. Unconnected calls include calls to built-in functions, which can never be connected. The Bank-of-Z calls include its Python files. Copybooks are recognised but not parsed.

Causes found so far, taken from the first error in each file:

| Cause | Where |
|---|---|
| Compiler options before the program (`CBL SQL`, `PROCESS CICS,...`) | all 45 Bank-of-Z programs |
| Numbers in columns 1 to 6 and text in columns 73 to 80, probably | CardDemo |
| `EXEC DLI` (IMS) and `ENTRY` | CardDemo |
| Not analysed yet; 111 of 579 files declare free format | GnuCOBOL contributions |
| Calls marked `not-in-project` (16,071), which should separate built-in functions from missing code | PFC 2025 |

## What the test does

1. Download each project at its pinned commit into a cache folder outside the repository.
2. Index it and record time, peak memory, files by parse status, and connections by kind, resolution and reason.
3. Index it again and check that nothing is parsed twice and the result is identical.
4. Compare with the previous numbers and fail if fewer files parse or fewer calls connect.
5. **Accuracy:** for each project, take 50 connections at random with a fixed seed and check them by hand against the source. Then choose 10 programs, list their calls by hand, and count the ones we missed.

It runs weekly and on request, not on every pull request.

## Finished when

- `docs/BENCHMARKS.md` holds the results for all four projects, including the hand-checked accuracy.
- No connection marked `exact` in the sample is wrong. Any that is wrong is a bug and gets an issue.
- Every cause that affects more than 5% of a project's files has a fix or an issue.
