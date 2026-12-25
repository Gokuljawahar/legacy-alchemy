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

## Current results

2026-12-22, code at `616e767`, on the machine described in `docs/BENCHMARKS.md`, one project at a time, nothing else running. Run with `python scripts/large_codebases.py measure`; the numbers are in `benchmarks/large_codebases.json`.

| Project | Full index | Second index | Peak memory | Main-language files fully parsed | Calls connected |
|---|---|---|---|---|---|
| PFC 2025 (after the `on X` fix) | 13.6 s | 10.4 s | 148 MB | 738 of 755 | 6,679 of 32,501 |
| GnuCOBOL contributions | 29.1 s | 22.6 s | 209 MB | 27 of 586 | 1,375 of 5,442 |
| CardDemo | 1.1 s | 0.6 s | 51 MB | 28 of 44 | 1,473 of 1,598 |
| Bank-of-Z | 1.2 s | 0.5 s | 53 MB | 7 of 45 | 970 of 1,478 |

PFC has fewer connected calls than in the first measurement because connections that were wrong are now left unresolved:

- 404 calls to an overloaded function where several versions take that many arguments. They used to go to the first version; now they are `unresolved` (`ambiguous-overload`). Another 333 moved to the version whose parameter count matches. (The overload fix first reported 474; 70 of those were event calls, and events cannot be overloaded. They now go to the nearest event or, see below, have no known owner.)
- 60 plain calls such as `Close(this)` and `Timer(...)`, which used to go to the window's `close` or `timer` event. PowerScript reaches an event only through `Event`, `call ancestor::event`, `TriggerEvent` or `PostEvent`. These calls are now `not-in-project`.
- 136 `call super::create` and `call super::destroy` in `on m_x.create` blocks for menu items that the file does not declare, because they are inherited from the ancestor menu (`examples/appexamp.pbl/m_sheetframe.srm:20`). These blocks used to be attached to the menu itself, so `super::` reached the ancestor menu's `create`. The owner is not guessed now: 499 such blocks in 15 files get a warning, and their calls are `owner-not-declared` (233 in all). 13 calls went the other way, from `ambiguous-overload` to connected.

PFC has 2 more calls than before (32,501): two calls on one line with different argument counts are no longer merged.

Two GnuCOBOL runs took 45 s on a day the machine was slower. The commit before these fixes took 44 s the same day, so compare times only within one session.

**Linux sees one more file.** The GnuCOBOL checkout has `tools/JC-SQL-Precompiler/MYSQL-PROCEDURES.CPY` and `tools/JC-SQL-Precompiler/mysql-procedures.cpy`. Windows keeps only one of them, so `git status` shows it as modified there. The baseline was made on Windows. The run fails only when a number falls, so the extra copybook on Linux cannot fail it.

## Ordinary COBOL files

2026-12-25. `READ`, `WRITE`, `REWRITE` and `DELETE` on files declared with `SELECT` were not in the graph at all; only CICS and SQL were. A record names its file only through the `FD` above it. A file belongs to its program: two programs that both use the DD name `INFILE` are not connected, because only the JCL says which dataset that is.

| Project | Statements found by a text search | Of these in the graph | File accesses in the graph with their file | File not known |
|---|---|---|---|---|
| CardDemo | 149 | 149 | 149 | 5 |
| Bank-of-Z | 31 | 31 | 31 | 0 |
| GnuCOBOL contributions | 1,443 | 813 | 378 | 654 |

The last two columns also count CICS-free statements that the search pattern does not match, such as two on one line, `RELEASE` and `RETURN`. "File not known" is mostly source that is misread (free format, #29) and records in copybooks. It is reported as unresolved, never guessed.

`python scripts/check_cobol_files.py` compares each of the 558 known files with a separate text scan that does not use our parser: **558 agree, 0 differ.** This was checked by a program, not by hand. Of these, 28 in GnuCOBOL are assigned to the whole source file, because its program was not recognised.

The baseline for connected calls changed: Bank-of-Z 970 to 903, because its four Python files are no longer parsed since prompt 02b, and CardDemo 1,473 to 1,487, because of its JCL.

Not recorded: `SORT ... USING` and `GIVING`, which the grammar does not tell apart, and `START`, which it does not know. `OPEN` and `CLOSE` are left out on purpose, because they do not say what is read or written.

## Accuracy

50 connected edges per project, drawn with a fixed seed (`python scripts/large_codebases.py sample --seed N`) and checked by hand against the source. The verdicts, with locations only, are in `benchmarks/accuracy/seed-13.json`, `seed-14.json` and `seed-15.json`. The samples themselves contain source lines and stay in the local cache.

| Sample | PFC 2025 | GnuCOBOL | CardDemo | Bank-of-Z |
|---|---|---|---|---|
| Seed 13, before the fixes below | 45 of 50 | 50 of 50 | 50 of 50 | 50 of 50 |
| Seed 14, after the overload fix | 49 of 50 | | | |
| Seed 15, after the `on X` fix | 49 of 50 | | | |

Every wrong edge in seeds 13 and 14 was marked `exact`, and each one is now fixed:

| Sample | Call | Was | Now |
|---|---|---|---|
| 13 #4, #8 | 4 and 5 arguments | first version (2 and 3 parameters) | `ambiguous-overload`: two versions take that many |
| 13 #11, #35 | 5 and 4 arguments | first version (2 and 1 parameters) | the version with 5 and 4 parameters |
| 13 #23 | a `date` argument | the `datetime` version | `ambiguous-overload`: argument types are not read |
| 14 #16 | `Timer(...)` | the window's `timer` event | `not-in-project`: the system function Timer |

In seed 15 all 50 targets are correct. #18 is counted wrong because of its caller: `on clicked;of_SendMessage ("pfc_help")` in `pfc libs/pfcwnsrv.pbl/pfc_m_master.srm:2370` is credited to the menu instead of the item `m_helptopics`, since old-style `on clicked` blocks are not recorded (issue drafted). #21 and #35 are correct but labelled `create-object` for a global function call (issue drafted).

## Recall

10 programs, chosen to cover all four projects, both GnuCOBOL formats and both CICS and batch. Their calls were listed by hand from the source: COBOL `PERFORM` targets (each end of a `THRU` counts), `CALL`, `EXEC CICS LINK` and `XCTL`; PowerBuilder function and event calls, `call ancestor::event`, `create` and `Open`. `GO TO`, inline `PERFORM` loops and `destroy` are not calls.

| Program | Format | Calls by hand | Recorded | Connected | Recorded, not connected | Not recorded | Recorded but not a call |
|---|---|---|---|---|---|---|---|
| GnuCOBOL `samples/socket/messagesend.cbl` | free | 8 | 1 | 0 | 1 | 7 | 0 |
| GnuCOBOL `tools/cntlines/cntlines.cbl` | free | 3 | 1 | 0 | 1 | 2 | 8 |
| GnuCOBOL `ipc/CBL_GC_SOCKET/sample/client.cob` | fixed | 14 | 14 | 6 | 8 | 0 | 0 |
| CardDemo `app/cbl/CBACT02C.cbl` | batch | 10 | 10 | 9 | 1 | 0 | 0 |
| CardDemo `app/cbl/COSGN00C.cbl` | CICS | 13 | 13 | 13 | 0 | 0 | 0 |
| Bank-of-Z `src/base/ims/cobol/IBLOGOUT.cbl` | IMS batch | 8 | 8 | 4 | 4 | 0 | 0 |
| Bank-of-Z `src/base/cics/cobol/CRDTAGY1.cbl` | CICS | 5 | 5 | 5 | 0 | 0 | 0 |
| PFC `examples/appexamp.pbl/w_actions.srw` | window | 12 | 12 | 6 | 6 | 0 | 0 |
| PFC `pfc libs/pfcapsrv.pbl/pfc_w_helpviewer.srw` | window | 9 | 9 | 3 | 6 | 0 | 0 |
| PFC `demoapp/peat.pbl/peat.sra` | application | 10 | 10 | 3 | 7 | 0 | 0 |
| **Total** | | **92** | **83** | **49** | **34** | **9** | **8** |

All 9 calls that were not recorded are in the two free-format files. The 8 recorded entries that are not calls come from GnuCOBOL loop syntax (`perform forever`, `exit perform cycle`) and from a `*>` comment, all in `cntlines.cbl`.

Why the 34 recorded calls are not connected:

| Reason | Calls | Correct? |
|---|---|---|
| Outside the project: runtime routines (`CBL_GC_SOCKET`, `C$SLEEP`, `CBLTDLI`, `CEE3ABD`, `CBL_DELETE_FILE`) and PowerScript system functions and methods (`UpperBound`, `CloseWithReturn`, `IsNull`, `CommandParm`, `Navigate`, `Move`, `Resize`, `create` of the system classes `dynamicdescriptionarea` and `dynamicstagingarea`) | 25 | Yes, but the 14 COBOL ones are labelled `partial-module` instead of saying the program is outside the project |
| Receiver declared with a known type (`n_cst_peat gnv_app`), not read | 3 | No |
| `call u_cb::clicked`: the ancestor is named, the resolver looks for a control | 2 | No |
| `call super::open` and `call super::resize`, where the ancestor chain stops at the two objects named `w_master` | 2 | Unresolved is right; the reason `not-in-ancestor` is not |
| A free-format program (`messagesend.cbl`) | 1 | No |
| `create n_tr`, with two objects of that name | 1 | Yes |

## Causes and their status

| Cause | Where | Status |
|---|---|---|
| Compiler options before the program (`CBL SQL`, `PROCESS CICS,...`) | all 45 Bank-of-Z programs, 73 lines | Fixed (13b): 0 → 7 of 45 fully parsed |
| Free format: the grammar reads columns 1 to 7 as sequence and indicator area, so `identification division` becomes the paragraph `DIVISION` | 320 of 579 GnuCOBOL programs (108 declare it) | Issue drafted |
| `partial-module` given to every unfound `CALL` once any file in the project has an error, including runtime routines | all 894 unfound GnuCOBOL `CALL`s, many of them runtime routines (`SYSTEM` 90, `CBL_*`, `C$*`); also CardDemo and Bank-of-Z | Issue drafted |
| Loop syntax recorded as paragraph calls (`perform forever`, `exit perform cycle`, a scope end after `exit perform`) | 200 GnuCOBOL calls (`FOREVER` 77, `CYCLE` 34, `END-*` 89), in fixed and free format | Issue drafted |
| Commas between `STRING` phrases; `FUNCTION MOD (a b)` | 25 and 6 of the 38 Bank-of-Z programs still with errors | Issue drafted |
| IMS: `EXEC DLI` and `ENTRY 'DLITCBL' USING` | 10 Bank-of-Z programs (`ENTRY`); 3 CardDemo programs each | Issue drafted |
| `COPY` between paragraphs in the procedure division | 5 of the 16 CardDemo programs with errors | Issue drafted |
| `PROGRAM-ID. X IS INITIAL.` | 2 CardDemo programs | Issue drafted |
| Not a cause: numbers in columns 1 to 6 and text in columns 73 to 80 | checked on a small example of our own: no error | |
| Two objects with one name (`w_master` in `pfemain.pbl` and `examples/exmmain.pbl`) cut the ancestor chain; the target's library list (`.pbt`) says which one applies | 164 of 2,586 PFC objects and controls, holding 4,230 calls | Issue drafted |
| Receivers declared with a project type are not read | about 3,200 of 7,029 `receiver-type-unknown` PFC calls (a rough count) | Issue drafted |
| `call ancestor::event` with a named ancestor | 304 PFC calls | Issue drafted |
| PowerScript system functions are labelled `not-in-project` like missing code | 16,132 PFC calls; the documented list needs a decision on scope and licence | Issue drafted |
| Calls not recorded: `super::of_x()`, `super::Event x()`, `Event x()` and `Post of_x()` with no object | 37 of 27,153 PFC invocations | Issue drafted |
| `on m_x.create` for a menu item inherited from the ancestor menu: the owner is not declared in the file | 499 blocks in 15 PFC menus, 233 calls `owner-not-declared` | Reported as a warning; issue drafted (352 of the 499 have exactly one matching item up the ancestor chain) |
| Old-style `on clicked` event blocks are not recorded | 11 blocks, all in `pfc libs/pfcwnsrv.pbl/pfc_m_master.srm` | Issue drafted (seed 15 #18) |
| A call to a global function is labelled `create-object` (seed 13 #37, `f_setPlatform(...)`) | PFC | Issue drafted |

## What the test does

1. Download each project at its pinned commit into a cache folder outside the repository.
2. Index it and record time, peak memory, files by parse status, and connections by kind, resolution and reason.
3. Index it again and check that nothing is parsed twice and the result is identical.
4. Compare with the previous numbers and fail if fewer files parse or fewer calls connect.
5. **Accuracy:** for each project, take 50 connections at random with a fixed seed and check them by hand against the source. Then choose 10 programs, list their calls by hand, and count the ones we missed.

It runs weekly and on request (`.github/workflows/large-codebases.yml`), not on every pull request.

## Finished when

- `docs/BENCHMARKS.md` holds the results for all four projects, including the hand-checked accuracy.
- No connection marked `exact` in the sample is wrong. Any that is wrong is a bug and gets an issue.
- Every cause that affects more than 5% of a project's files has a fix or an issue.
