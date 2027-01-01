"""Relate is the canonical legacy-code graph; SQLite holds workflow state."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
import relate

from legacy_alchemy.services.query import NoIndex, open_query


def _count(path: Path, statement: str) -> int:
    conn = relate.connect(str(path), read_only=True)
    try:
        rows = list(conn.execute(statement, read_only=True))
    finally:
        conn.close()
    return int(rows[0]["n"])


def test_index_writes_code_facts_to_relate_not_sqlite(
    analysed_project: Path,
) -> None:
    legacy = analysed_project / ".legacy-alchemy"
    graph = legacy / "code.rl"
    assert graph.exists()
    assert _count(graph, "MATCH (f:File) RETURN count(f) AS n") == 3
    assert _count(graph, "MATCH (e:Entity) RETURN count(e) AS n") == 8

    db = sqlite3.connect(legacy / "state.db")
    try:
        tables = {
            row[0]
            for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        assert {
            "source_files",
            "entities",
            "edges",
            "data_stores",
            "dependencies",
            "graph_state",
            "graph_pending",
        }.isdisjoint(tables)
    finally:
        db.close()


def test_product_code_never_reads_sqlite_graph_repositories() -> None:
    src = Path(__file__).parents[2] / "src" / "legacy_alchemy"
    forbidden = (
        "store.files",
        "store.entities",
        "store.edges",
        "store.data_stores",
        "store.dependencies",
        "store.graph_state",
        "_store.files",
        "_store.entities",
        "_store.edges",
        "_store.graph_state",
        "SqliteFiles",
        "SqliteEntities",
        "SqliteEdges",
        "SqliteDependencies",
        "SqliteGraphState",
        "SqliteDataStores",
    )
    offenders = [
        path.relative_to(src).as_posix()
        for path in sorted(src.rglob("*.py"))
        if any(token in path.read_text(encoding="utf-8") for token in forbidden)
    ]
    assert offenders == []


def test_product_queries_require_the_canonical_relate_graph(
    analysed_project: Path,
) -> None:
    legacy = analysed_project / ".legacy-alchemy"
    with open_query(legacy) as graph:
        graph.cypher("MATCH (f:File) RETURN count(f) AS n")
    (legacy / "code.rl").unlink()

    with pytest.raises(NoIndex, match="code.rl"), open_query(legacy):
        pass
