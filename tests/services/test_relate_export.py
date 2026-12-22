"""Task 11: the relate export is rebuilt when its generation is behind."""

from __future__ import annotations

import json
from pathlib import Path

from click.testing import CliRunner

from legacy_alchemy import mcp_server as m
from legacy_alchemy.cli import main
from legacy_alchemy.cypher import relate_export
from legacy_alchemy.services.query import open_query


def _count_files(root: Path) -> int:
    out = json.loads(
        m.la_graph_cypher(str(root), "MATCH (f:File) RETURN count(f) AS n")
    )
    return int(out["rows"][0]["n"])


def test_export_follows_the_index_generation(
    analysed_project: Path, runner: CliRunner
) -> None:
    legacy = analysed_project / ".legacy-alchemy"
    export = legacy / relate_export.GRAPH_FILE
    assert _count_files(analysed_project) == 3
    first = relate_export.generation_of(export)
    assert first is not None

    # Unchanged index: the export is reused, not rebuilt
    mtime = export.stat().st_mtime_ns
    assert _count_files(analysed_project) == 3
    assert export.stat().st_mtime_ns == mtime

    # A new index makes it stale; the next query rebuilds it
    (analysed_project / "src" / "extra.py").write_text(
        "def extra():\n    return 1\n", encoding="utf-8", newline="\n"
    )
    assert runner.invoke(main, ["analyze", "src", "--force"]).exit_code == 0
    with open_query(legacy) as q:
        assert relate_export.generation_of(export) != q._store.graph_state.generation(
            q._pid
        )
    assert _count_files(analysed_project) == 4
    assert relate_export.generation_of(export) == first + 1


def test_a_damaged_export_is_rebuilt(analysed_project: Path) -> None:
    export = analysed_project / ".legacy-alchemy" / relate_export.GRAPH_FILE
    export.write_bytes(b"not a relate database")
    assert relate_export.generation_of(export) is None
    assert _count_files(analysed_project) == 3


def test_only_the_cypher_package_imports_relate() -> None:
    import ast

    src = Path(__file__).parents[2] / "src" / "legacy_alchemy"
    offenders = []
    for path in sorted(src.rglob("*.py")):
        rel = path.relative_to(src).as_posix()
        if rel.startswith(("cypher/", "graph/legacy.py")):  # legacy.py: task 12
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            if any(n == "relate" or n.startswith("relate.") for n in names):
                offenders.append(rel)
    assert offenders == []
