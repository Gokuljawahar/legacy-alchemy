"""Compare the COBOL file accesses in the graph with a plain text scan.

    python scripts/check_cobol_files.py carddemo bank-of-z gnucobol-contrib

For every READ, WRITE, REWRITE and DELETE edge the scan finds the program
around the line and the FD above the record, without using our parser. Uses
the copies that `scripts/large_codebases.py` downloaded. Exits 1 when an edge
names another file than the text does.
"""

from __future__ import annotations

import re
import sys
import tempfile
from collections import Counter
from pathlib import Path

from large_codebases import default_cache

from legacy_alchemy.services.indexing import index_project
from legacy_alchemy.services.query import QueryService
from legacy_alchemy.store import open_store

_NAME = r"([A-Z0-9_-]+)"
_PROGRAM = re.compile(rf"\bPROGRAM-ID\s*\.\s*['\"]?{_NAME}")
_FD = re.compile(rf"\s*(?:FD|SD)\s+{_NAME}")
_RECORD = re.compile(rf"\s*0?1\s+{_NAME}")
_OTHER = re.compile(
    r"\b(WORKING-STORAGE|LINKAGE|LOCAL-STORAGE|SCREEN|REPORT)\s+SECTION"
    r"|\bPROCEDURE\s+DIVISION"
)


def scan(source: str) -> tuple[dict[int, str], dict[tuple[str, str], set[str]]]:
    """(the program at each line, the files that declare each record)"""
    program, fd, in_files = "", "", False
    programs: dict[int, str] = {}
    records: dict[tuple[str, str], set[str]] = {}
    for number, line in enumerate(source.splitlines(), 1):
        comment = line[6:7] in ("*", "/") or line.lstrip().startswith("*>")
        text = "" if comment else line[6:72].upper()
        if m := _PROGRAM.search(text):
            program, fd, in_files = m[1], "", False
        programs[number] = program
        if re.search(r"\bFILE\s+SECTION\s*\.", text):
            fd, in_files = "", True
        elif _OTHER.search(text):
            in_files = False
        if in_files and (m := _FD.match(text)):
            fd = m[1]
        elif in_files and fd and (m := _RECORD.match(text)):
            records.setdefault((program, m[1]), set()).add(fd)
    return programs, records


def check(name: str) -> tuple[Counter[str], list[str]]:
    root = default_cache() / name
    seen: Counter[str] = Counter()
    wrong: list[str] = []
    scans = {}
    with (
        tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp,
        open_store(Path(tmp) / "state.db") as store,
    ):
        project = index_project(store, root, project_root=root).project_id
        graph = QueryService(store, project)
        for edge in (edge for edge in graph.edge_rows if edge.kind == "ACCESSES"):
            path = edge.src_node_id.partition("::")[0]
            if edge.reason == "store-not-declared":
                seen["file not known"] += 1
                continue
            if edge.dst_store is None or edge.dst_store.kind != "file":
                continue
            if not edge.dst_store.qualifier:  # a CICS file
                continue
            if path not in scans:
                raw = (root / path).read_text(encoding="utf-8", errors="replace")
                scans[path] = scan(raw)
            programs, records = scans[path]
            program, owner = programs.get(edge.line, ""), edge.dst_store.qualifier
            right = owner in (path, program) or owner.endswith(f".{program}")
            if edge.reason == "record-of-file":
                right &= records.get((program, edge.dst_ref)) == {edge.dst_store.name}
            seen["right" if right else "WRONG"] += 1
            if not right:
                wrong.append(f"{path}:{edge.line} {edge.dst_ref} -> {edge.dst_store}")
    return seen, wrong


def main(names: list[str]) -> int:
    bad = 0
    for name in names or ["carddemo", "bank-of-z", "gnucobol-contrib"]:
        seen, wrong = check(name)
        print(name, dict(seen), *wrong, sep="\n  ")
        bad += len(wrong)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
