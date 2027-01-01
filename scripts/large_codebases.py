"""Index large open-source legacy projects and measure the result.

    python scripts/large_codebases.py measure [PROJECT ...] [--cache DIR]

See docs/LARGE_CODEBASES.md. The projects are downloaded at pinned commits into
a cache folder outside the repository (default: %LOCALAPPDATA% or
~/.cache, then legacy-alchemy/corpus) and never committed. Nothing from them is
built or run; indexing only reads their files.

An existing project folder is only checked (`git rev-parse HEAD`), never
changed. A missing one is fetched: `git init`, a shallow fetch of the pinned
commit, checkout with autocrlf off.

Results go to <cache>/results/<project>.json and are printed as a table.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

#: Lines are counted in these languages only (docs/LARGE_CODEBASES.md).
MAIN_LANGUAGES = ("cobol", "copybook", "jcl", "pli", "powerbuilder")


@dataclass(frozen=True)
class Project:
    name: str
    url: str
    commit: str
    language: str  # the main language whose parse status is reported


PROJECTS = {
    p.name: p
    for p in (
        Project(
            "pfc-2025",
            "https://github.com/OpenSourcePFCLibraries/2025-Solution.git",
            "aebc16b8d8ededa95148321f2b842c00821ee1ec",
            "powerbuilder",
        ),
        Project(
            "gnucobol-contrib",
            "https://github.com/OCamlPro/gnucobol-contrib.git",
            "14cccb4dd015921682743caeec867d70d966dc69",
            "cobol",
        ),
        Project(
            "carddemo",
            "https://github.com/aws-samples/aws-mainframe-modernization-carddemo.git",
            "59cc6c2fd7ebd7ef7925cad552a01a4b8b6e4d5e",
            "cobol",
        ),
        Project(
            "bank-of-z",
            "https://github.com/IBM/Bank-of-Z.git",
            "d61b8b9954413cf313bb565aee8c63848496c4e9",
            "cobol",
        ),
    )
}


def default_cache() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/.cache")
    return Path(base) / "legacy-alchemy" / "corpus"


# ---------------------------------------------------------------------------
# Download
# ---------------------------------------------------------------------------


class FetchError(RuntimeError):
    pass


def _git(*args: str, cwd: Path | None = None) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise FetchError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout.strip()


def fetch(project: Project, cache: Path) -> Path:
    """The project's folder at its pinned commit; download it if missing.

    An existing folder is checked, never changed: a different commit is an
    error. (A clean `git status` is not required: on Windows one
    gnucobol-contrib file differs only in case from another and shows as
    modified.)
    """
    folder = cache / project.name
    if folder.exists():
        head = _git("rev-parse", "HEAD", cwd=folder)
        if head != project.commit:
            raise FetchError(
                f"{folder} is at {head[:12]}, expected {project.commit[:12]}; "
                "remove it to download the pinned commit"
            )
        return folder
    folder.parent.mkdir(parents=True, exist_ok=True)
    tmp = folder.with_name(folder.name + ".partial")
    if tmp.exists():
        raise FetchError(f"{tmp} exists from an earlier failed download; remove it")
    tmp.mkdir()
    _git("init", "-q", cwd=tmp)
    _git("config", "core.autocrlf", "false", cwd=tmp)
    _git("remote", "add", "origin", project.url, cwd=tmp)
    _git("fetch", "-q", "--depth", "1", "origin", project.commit, cwd=tmp)
    _git("-c", "advice.detachedHead=false", "checkout", "-q", "FETCH_HEAD", cwd=tmp)
    head = _git("rev-parse", "HEAD", cwd=tmp)
    if head != project.commit:
        raise FetchError(f"fetched {head[:12]}, expected {project.commit[:12]}")
    tmp.rename(folder)
    return folder


# ---------------------------------------------------------------------------
# Measurement (runs in a child process, so peak memory is per project)
# ---------------------------------------------------------------------------


def _peak_memory_bytes() -> int | None:
    """Peak resident memory of this process, as the operating system counts it."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        kernel32 = ctypes.WinDLL("kernel32")  # type: ignore[attr-defined]
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        info = kernel32.K32GetProcessMemoryInfo
        info.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
        info.restype = wintypes.BOOL
        c = Counters()
        c.cb = ctypes.sizeof(Counters)
        ok = info(kernel32.GetCurrentProcess(), ctypes.byref(c), c.cb)
        return int(c.PeakWorkingSetSize) if ok else None
    try:
        import resource
    except ImportError:
        return None
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(peak) if sys.platform == "darwin" else int(peak) * 1024


def measure_one(project: Project, folder: Path, db: Path) -> dict[str, Any]:
    """Index *folder* into a fresh *db* and describe the result."""
    from legacy_alchemy.cypher.relate_graph import graph_path
    from legacy_alchemy.services.indexing import index_project
    from legacy_alchemy.services.query import QueryService
    from legacy_alchemy.store import open_store

    graph_file = graph_path(db)
    for path in [*db.parent.glob(db.name + "*"), graph_file]:
        path.unlink(missing_ok=True)
    for path in graph_file.parent.glob(f"{graph_file.stem}.tmp-*{graph_file.suffix}"):
        path.unlink(missing_ok=True)
    start = time.perf_counter()
    with open_store(db, backup=False) as store:
        report = index_project(store, folder)
        seconds = time.perf_counter() - start
        graph = QueryService(store, report.project_id)
        files = list(graph.source_files)
        edges = list(graph.edge_rows)
        # Incremental parse cache is in Relate: a second run parses nothing and
        # reconstructs an identical canonical graph.
        start = time.perf_counter()
        again = index_project(store, folder)
        reindex_seconds = time.perf_counter() - start
        graph = QueryService(store, again.project_id)
        same = sorted(_edge_key(edge) for edge in graph.edge_rows)
        identical = same == sorted(_edge_key(edge) for edge in edges)
    status: Counter[str] = Counter()
    lines = 0
    for f in files:
        if f.language in MAIN_LANGUAGES:
            lines += f.lines
        if f.language == project.language:
            status[f.parse_status] += 1
    by_kind: Counter[str] = Counter()
    by_reason: Counter[str] = Counter()
    for e in edges:
        by_kind[f"{e.kind} {e.resolution}"] += 1
        by_reason[f"{e.kind} {e.resolution} {e.reason}"] += 1
    calls = [e for e in edges if e.kind == "CALLS"]
    return {
        "project": project.name,
        "commit": project.commit,
        "seconds": round(seconds, 1),
        "reindex_seconds": round(reindex_seconds, 1),
        "reindex_parsed": len(again.parsed),
        "reindex_identical": identical,
        "peak_memory_mb": (
            round(m / 2**20) if (m := _peak_memory_bytes()) is not None else None
        ),
        "files": len(files),
        "files_by_language": dict(sorted(Counter(f.language for f in files).items())),
        "main_language": project.language,
        "main_files_by_status": dict(sorted(status.items())),
        "main_language_lines": lines,
        "calls": len(calls),
        "calls_connected": sum(1 for e in calls if e.resolution != "unresolved"),
        "edges_by_kind": dict(sorted(by_kind.items())),
        "edges_by_reason": dict(sorted(by_reason.items())),
    }


def _edge_key(e: Any) -> tuple[Any, ...]:
    """A sortable identity of an edge (None becomes "")."""
    return (
        e.kind,
        e.src_node_id,
        e.dst_node_id or "",
        e.dst_ref,
        e.line,
        e.resolution,
        e.reason,
        e.candidates,
        repr(e.dst_store),
        e.op or "",
    )


def _measure_in_child(project: Project, folder: Path, out: Path) -> dict[str, Any]:
    db = out.parent / f"{project.name}.state.db"
    proc = subprocess.run(
        [
            sys.executable,
            __file__,
            "_child",
            project.name,
            str(folder),
            str(db),
            str(out),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise RuntimeError(f"{project.name}: indexing failed\n{proc.stderr[-3000:]}")
    result: dict[str, Any] = json.loads(out.read_text(encoding="utf-8"))
    return result


def _platform() -> str:
    import platform

    return (
        f"{platform.system()} {platform.release()}, Python {platform.python_version()}"
    )


def _print(results: list[dict[str, Any]]) -> None:
    print(f"\n{_platform()}")
    print(
        f"{'Project':18} {'Time':>7} {'Again':>7} {'Memory':>8} {'Files':>6} "
        f"{'Main parsed':>13} {'Lines':>9} {'Calls connected':>17}"
    )
    for r in results:
        st = r["main_files_by_status"]
        main = sum(st.values())
        mem = f"{r['peak_memory_mb']} MB" if r["peak_memory_mb"] is not None else "?"
        print(
            f"{r['project']:18} {r['seconds']:>6}s {r['reindex_seconds']:>6}s "
            f"{mem:>8} {r['files']:>6} "
            f"{st.get('parsed', 0):>6} of {main:<5} {r['main_language_lines']:>9} "
            f"{r['calls_connected']:>7} of {r['calls']:<7}"
        )


# ---------------------------------------------------------------------------
# Regressions and budgets
# ---------------------------------------------------------------------------

BASELINE = Path(__file__).parents[1] / "benchmarks" / "large_codebases.json"

#: docs/BENCHMARKS.md, for PFC 2025 on a machine like the one described there
BUDGETS = {
    "pfc-2025": {"seconds": 30.0, "reindex_seconds": 25.0, "peak_memory_mb": 300}
}


def compare(results: list[dict[str, Any]], baseline: dict[str, Any]) -> list[str]:
    """Problems: fewer files fully parsed or fewer calls connected than the
    baseline, a budget exceeded, or a second run that parsed or changed."""
    problems: list[str] = []
    for r in results:
        name = r["project"]
        if r["reindex_parsed"] or not r["reindex_identical"]:
            problems.append(f"{name}: the second run parsed files or changed edges")
        base = baseline.get(name)
        if base is not None:
            parsed = r["main_files_by_status"].get("parsed", 0)
            if parsed < base["main_files_parsed"]:
                problems.append(
                    f"{name}: {parsed} files fully parsed, "
                    f"baseline {base['main_files_parsed']}"
                )
            if r["calls_connected"] < base["calls_connected"]:
                problems.append(
                    f"{name}: {r['calls_connected']} calls connected, "
                    f"baseline {base['calls_connected']}"
                )
        for key, limit in BUDGETS.get(name, {}).items():
            value = r.get(key)
            if value is not None and value > limit:
                problems.append(f"{name}: {key} {value} exceeds the budget {limit}")
    return problems


def baseline_of(results: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        r["project"]: {
            "commit": r["commit"],
            "main_files_parsed": r["main_files_by_status"].get("parsed", 0),
            "calls_connected": r["calls_connected"],
        }
        for r in results
    }


# ---------------------------------------------------------------------------
# Accuracy sample
# ---------------------------------------------------------------------------

SAMPLE_SEED = 13
SAMPLE_SIZE = 50
SAMPLE_KINDS = ("CALLS", "INCLUDES", "INHERITS", "ACCESSES")


def sample(
    project: Project, folder: Path, db: Path, out: Path, seed: int = SAMPLE_SEED
) -> int:
    """Write 50 random connections, each with its source line and the target's
    definition line, to *out* (Markdown). Returns the number written.

    The file holds third-party source text, so it stays in the cache folder.
    """
    import random

    from legacy_alchemy.scanner import source_lines
    from legacy_alchemy.services.query import QueryService
    from legacy_alchemy.store import open_store

    with open_store(db, backup=False) as store:
        project_row = store.projects.get_by_root(str(folder.resolve()))
        if project_row is None:
            raise RuntimeError(f"{folder} has not been indexed")
        graph = QueryService(store, project_row.id)
        units = {entity.node_id: entity for entity in graph.entity_rows}
        edges = sorted(
            (
                edge
                for edge in graph.edge_rows
                if edge.kind in SAMPLE_KINDS and edge.resolution != "unresolved"
            ),
            key=_edge_key,
        )
    picked = random.Random(seed).sample(edges, min(SAMPLE_SIZE, len(edges)))
    lines_of: dict[str, list[str]] = {}

    def line(path: str, n: int) -> str:
        if path not in lines_of:
            lines_of[path] = source_lines(folder / path)
        text = lines_of[path][n - 1] if 0 < n <= len(lines_of[path]) else ""
        return text.strip().replace("|", "\\|")[:120]

    rows = [
        f"# Accuracy sample: {project.name}",
        "",
        f"Commit `{project.commit}`, seed {seed}, {len(picked)} of "
        f"{len(edges)} connected edges ({', '.join(SAMPLE_KINDS)}).",
        "",
        "| # | Kind | Resolution (reason) | Source | Source line | Target | "
        "Target line | Verdict |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for i, e in enumerate(picked, 1):
        src = units[e.src_node_id]
        if e.dst_store is not None:
            store_name = ".".join(
                x for x in (e.dst_store.qualifier, e.dst_store.name) if x
            )
            target, target_line = f"{e.dst_store.kind} {store_name} ({e.op})", ""
        else:
            dst = units[e.dst_node_id or ""]
            target = f"`{dst.node_id}` {dst.path}:{dst.start_line}-{dst.end_line}"
            target_line = line(dst.path, dst.start_line)
        rows.append(
            f"| {i} | {e.kind} | {e.resolution} ({e.reason}) | {src.path}:{e.line} | "
            f"`{line(src.path, e.line)}` | {target} | `{target_line}` | |"
        )
    out.write_text("\n".join(rows) + "\n", encoding="utf-8", newline="\n")
    return len(picked)


def main(argv: list[str]) -> int:
    if argv[:1] == ["_child"]:
        name, folder, db, out = argv[1:5]
        result = measure_one(PROJECTS[name], Path(folder), Path(db))
        Path(out).write_text(
            json.dumps(result, indent=1) + "\n", encoding="utf-8", newline="\n"
        )
        return 0
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["measure", "sample"])
    parser.add_argument("projects", nargs="*", help=", ".join(PROJECTS))
    parser.add_argument("--cache", type=Path, default=default_cache())
    parser.add_argument(
        "--update-baseline",
        action="store_true",
        help="write the results as the new baseline (benchmarks/large_codebases.json)",
    )
    parser.add_argument("--seed", type=int, default=SAMPLE_SEED, help="for sample")
    args = parser.parse_args(argv)
    names = args.projects or list(PROJECTS)
    unknown = [n for n in names if n not in PROJECTS]
    if unknown:
        parser.error(f"unknown project(s): {', '.join(unknown)}")
    results_dir = args.cache / "results"
    results_dir.mkdir(parents=True, exist_ok=True)
    if args.command == "sample":
        for name in names:
            project = PROJECTS[name]
            folder = fetch(project, args.cache)
            out = results_dir / f"{name}.seed-{args.seed}.sample.md"
            db = results_dir / f"{name}.state.db"
            n = sample(project, folder, db, out, args.seed)
            print(f"{name}: {n} connections in {out}")
        return 0
    results = []
    for name in names:
        project = PROJECTS[name]
        folder = fetch(project, args.cache)
        print(f"{name}: indexing {folder}", flush=True)
        results.append(_measure_in_child(project, folder, results_dir / f"{name}.json"))
    _print(results)
    if args.update_baseline:
        BASELINE.parent.mkdir(parents=True, exist_ok=True)
        BASELINE.write_text(
            json.dumps(baseline_of(results), indent=1, sort_keys=True) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        print(f"baseline written to {BASELINE}")
        return 0
    baseline = (
        json.loads(BASELINE.read_text(encoding="utf-8")) if BASELINE.exists() else {}
    )
    problems = compare(results, baseline)
    for problem in problems:
        print(f"FAIL {problem}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
