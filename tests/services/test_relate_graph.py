"""The product reads and writes one canonical Relate graph."""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from legacy_alchemy import mcp_server as m
from legacy_alchemy.cli import main
from legacy_alchemy.cypher import relate_graph


def _count_files(root: Path) -> int:
    out = json.loads(
        m.la_graph_cypher(str(root), "MATCH (f:File) RETURN count(f) AS n")
    )
    return int(out["rows"][0]["n"])


def test_index_replaces_the_canonical_graph_with_a_new_generation(
    analysed_project: Path, runner: CliRunner
) -> None:
    legacy = analysed_project / ".legacy-alchemy"
    graph = legacy / relate_graph.GRAPH_FILE
    first = relate_graph.generation_of(graph)
    assert first is not None
    assert _count_files(analysed_project) == 3

    (analysed_project / "src" / "extra.tl").write_text(
        "def extra\n# 1\n", encoding="utf-8", newline="\n"
    )
    result = runner.invoke(main, ["index", "src"])
    assert result.exit_code == 0, result.output
    assert _count_files(analysed_project) == 4
    assert relate_graph.generation_of(graph) > first


def test_a_damaged_graph_requires_and_accepts_a_reindex(
    analysed_project: Path, runner: CliRunner
) -> None:
    graph = analysed_project / ".legacy-alchemy" / relate_graph.GRAPH_FILE
    graph.write_bytes(b"not a relate database")
    assert relate_graph.generation_of(graph) is None
    assert "error" in json.loads(
        m.la_graph_cypher(str(analysed_project), "MATCH (f:File) RETURN count(f) AS n")
    )

    result = runner.invoke(main, ["index", "src"])
    assert result.exit_code == 0, result.output
    assert _count_files(analysed_project) == 3


_HOLD_GRAPH_LOCK = """
import sys, time
from pathlib import Path
from legacy_alchemy.cypher.relate_graph import write_lock
with write_lock(Path(sys.argv[1])):
    print("locked", flush=True)
    time.sleep(120)
"""


def test_a_second_graph_writer_is_refused_and_a_crash_releases_the_lock(
    tmp_path: Path,
) -> None:
    graph = tmp_path / "code.rl"
    python = getattr(sys, "_base_executable", sys.executable)
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}
    holder = subprocess.Popen(
        [python, "-c", _HOLD_GRAPH_LOCK, str(graph)],
        stdout=subprocess.PIPE,
        text=True,
        env=env,
    )
    assert holder.stdout is not None and holder.stdout.readline().strip() == "locked"
    try:
        with pytest.raises(relate_graph.GraphError, match=r"process \d+"):
            with relate_graph.write_lock(graph):
                pass
    finally:
        holder.kill()
        holder.wait()
    with relate_graph.write_lock(graph):
        pass


def test_only_the_cypher_adapter_imports_relate() -> None:
    src = Path(__file__).parents[2] / "src" / "legacy_alchemy"
    offenders = []
    for path in sorted(src.rglob("*.py")):
        rel = path.relative_to(src).as_posix()
        if rel.startswith("cypher/"):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            if any(name == "relate" or name.startswith("relate.") for name in names):
                offenders.append(rel)
    assert offenders == []
