# Benchmarks

Measured numbers only. Each entry states the machine, the code commit and the
command, so it can be repeated.

## Indexing PFC 2025 (platform-v1 task 13)

[PFC 2025](https://github.com/OpenSourcePFCLibraries/2025-Solution) (MIT) at
`aebc16b8d8ededa95148321f2b842c00821ee1ec`: 905 files, 755 of them PowerBuilder
objects with 359,629 lines, plus 150 DataWindows. Lines are counted the way the
index counts them (newlines plus one), which can differ slightly from other
tools.

**Command**

```
python scripts/large_codebases.py measure pfc-2025
```

It indexes the project into a fresh database in a child process, then indexes
it a second time without changes.

**Machine:** AMD Ryzen 7 8845HS (8 cores, 16 threads), 15.3 GB RAM, NVMe SSD,
Windows 11 10.0.26300, Python 3.14.10, tree-sitter 0.27.0. Nothing else was
running.

**Code:** `src/` at commit `38c6978` (the measurement script is in this pull
request).

| Run | Full index | Second index, nothing changed | Peak memory | PowerBuilder files fully parsed | Calls connected |
|---|---|---|---|---|---|
| 1 | 13.9 s | 10.6 s | 144 MB | 738 of 755 | 7,336 of 32,499 |
| 2 | 12.8 s | 10.7 s | 144 MB | 738 of 755 | 7,336 of 32,499 |
| 3 | 13.1 s | 10.7 s | 144 MB | 738 of 755 | 7,336 of 32,499 |

Peak memory is the process's peak working set as Windows reports it, for both
index runs together. A single full index peaked at 101 to 102 MB in three
earlier runs.

The second index parsed no file (R2.5) and produced the same edges. It still
takes about 80% of the time of a full index: resolving the whole project and
rewriting every entity and edge cost more than parsing. Writing only the rows
that changed would make re-analysis much faster.

### Budgets (proposed)

For a project of about 360,000 lines on a machine like the one above. The weekly
large-codebase run (task 13a) fails when a run exceeds them.

| Measure | Budget | Measured (worst of 3) |
|---|---|---|
| Full index | 30 s | 13.9 s |
| Second index, nothing changed | 25 s | 10.7 s |
| Peak memory, both runs | 300 MB | 144 MB |

The budgets are about twice the measurements, so that slower CI machines pass
while a real regression (an accidentally quadratic step, a cache that stops
working) does not.

## PFC 2025 after the overload and event fixes (task 13a)

Same machine and command, code at `616e767`, one run: full index 15.7 s, second
index 12.8 s, peak memory 147 MB, 738 of 755 files fully parsed, 6,802 of 32,501
calls connected. All three budgets are still met. Connected calls fell because
wrong connections are now refused (`docs/LARGE_CODEBASES.md`, Current results).
The other three projects are measured there as well.