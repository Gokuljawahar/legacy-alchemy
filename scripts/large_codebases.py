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
    from legacy_alchemy.services.indexing import index_project
    from legacy_alchemy.store import open_store

    for p in db.parent.glob(db.name + "*"):
        p.unlink()
    start = time.perf_counter()
    with open_store(db, backup=False) as store:
        report = index_project(store, folder)
        seconds = time.perf_counter() - start
        files = store.files.for_project(report.project_id)
        edges = store.edges.for_project(report.project_id)
        # R2.5: a second run on unchanged files parses nothing and changes nothing
        start = time.perf_counter()
        again = index_project(store, folder)
        reindex_seconds = time.perf_counter() - start
        same = sorted(_edge_key(e) for e in store.edges.for_project(again.project_id))
        identical = same == sorted(_edge_key(e) for e in edges)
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


def main(argv: list[str]) -> int:
    if argv[:1] == ["_child"]:
        name, folder, db, out = argv[1:5]
        result = measure_one(PROJECTS[name], Path(folder), Path(db))
        Path(out).write_text(
            json.dumps(result, indent=1) + "\n", encoding="utf-8", newline="\n"
        )
        return 0
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["measure"])
    parser.add_argument("projects", nargs="*", help=", ".join(PROJECTS))
    parser.add_argument("--cache", type=Path, default=default_cache())
    args = parser.parse_args(argv)
    names = args.projects or list(PROJECTS)
    unknown = [n for n in names if n not in PROJECTS]
    if unknown:
        parser.error(f"unknown project(s): {', '.join(unknown)}")
    results_dir = args.cache / "results"
    results_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for name in names:
        project = PROJECTS[name]
        folder = fetch(project, args.cache)
        print(f"{name}: indexing {folder}", flush=True)
        results.append(_measure_in_child(project, folder, results_dir / f"{name}.json"))
    _print(results)
    bad = [
        r["project"]
        for r in results
        if r["reindex_parsed"] or not r["reindex_identical"]
    ]
    if bad:
        print(f"Second run parsed files again or changed the result: {bad}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
