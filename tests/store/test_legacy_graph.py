"""Migration 0004 and the store API for legacy-language facts (task 8).

COBOL and PowerBuilder units have kinds beyond Python's four, COPY becomes an
INCLUDES edge, and data use (EXEC SQL, CICS READ, DataWindows) becomes an
ACCESSES edge to a row in `data_stores`.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from legacy_alchemy.store import Store, StoreError
from legacy_alchemy.store.migrate import load_migrations, migrate
from legacy_alchemy.store.models import (
    DataStoreRef,
    EdgeInput,
    EntityInput,
    FileInput,
)
from legacy_alchemy.store.sqlite import SqliteStore

ACCOUNT = DataStoreRef("table", "ACCOUNT", "PROD")
ACCTDAT = DataStoreRef("file", "ACCTDAT")


@pytest.fixture
def store(tmp_path: Path) -> Iterator[Store]:
    s = SqliteStore.open(tmp_path / "state.db")
    yield s
    s.close()


def seed_cobol(store: Store) -> int:
    pid = store.projects.create("cbl", "/repo").id
    fid = store.files.upsert(pid, FileInput("A.cbl", "cobol", "h", lines=40)).id
    store.entities.replace_for_file(
        pid,
        fid,
        [
            EntityInput("A.cbl::A.cbl", "module", "A", "A.cbl", 1, 40),
            EntityInput("A.cbl::A", "program", "A", "A", 1, 40, "A.cbl::A.cbl"),
            EntityInput(
                "A.cbl::A.1000-READ",
                "paragraph",
                "1000-READ",
                "A.1000-READ",
                10,
                20,
                "A.cbl::A",
                spelling="1000-Read",
            ),
        ],
    )
    cid = store.files.upsert(pid, FileInput("CPY.cpy", "copybook", "h2")).id
    store.entities.replace_for_file(
        pid, cid, [EntityInput("CPY.cpy::CPY", "module", "CPY", "CPY", 1, 1)]
    )
    return pid


def access(
    store_ref: DataStoreRef | None, op: str | None, resolution: str = "exact"
) -> EdgeInput:
    return EdgeInput(
        "ACCESSES",
        "A.cbl::A.1000-READ",
        None,
        store_ref.name if store_ref else "WS-FILE",
        12,
        resolution,  # type: ignore[arg-type]
        "named-store" if store_ref else "variable-not-constant",
        dst_store=store_ref,
        op=op,  # type: ignore[arg-type]
    )


# --- units ----------------------------------------------------------------------


def test_legacy_unit_kinds_and_spelling_are_stored(store: Store) -> None:
    pid = seed_cobol(store)
    para = store.entities.get_by_node_id(pid, "A.cbl::A.1000-READ")
    assert para is not None
    assert (para.kind, para.spelling) == ("paragraph", "1000-Read")
    assert store.entities.counts(pid).by_kind == {
        "module": 2,
        "program": 1,
        "paragraph": 1,
    }


def test_an_empty_unit_kind_is_still_rejected(store: Store) -> None:
    pid = store.projects.create("x", "/x").id
    fid = store.files.upsert(pid, FileInput("a.cbl", "cobol", "h")).id
    with pytest.raises(StoreError):
        store.entities.replace_for_file(
            pid, fid, [EntityInput("a.cbl::a", "", "a", "a", 1, 1)]
        )


# --- INCLUDES and ACCESSES --------------------------------------------------------


def test_includes_edge_round_trips(store: Store) -> None:
    pid = seed_cobol(store)
    store.edges.replace_all(
        pid,
        [
            EdgeInput(
                "INCLUDES", "A.cbl::A", "CPY.cpy::CPY", "CPY", 5, "exact", "copybook"
            )
        ],
    )
    (edge,) = store.edges.outgoing(pid, "A.cbl::A", "INCLUDES")
    assert (edge.dst_node_id, edge.reason, edge.dst_store, edge.op) == (
        "CPY.cpy::CPY",
        "copybook",
        None,
        None,
    )


def test_accesses_edges_point_at_data_stores(store: Store) -> None:
    pid = seed_cobol(store)
    store.edges.replace_all(
        pid,
        [
            access(ACCOUNT, "read"),
            access(ACCOUNT, "update"),
            access(ACCTDAT, "read"),
            access(None, "read", "unresolved"),
        ],
    )
    out = store.edges.outgoing(pid, "A.cbl::A.1000-READ", "ACCESSES")
    assert [(e.dst_store, e.op, e.resolution) for e in out] == [
        (ACCOUNT, "read", "exact"),
        (ACCOUNT, "update", "exact"),
        (ACCTDAT, "read", "exact"),
        (None, "read", "unresolved"),
    ]
    assert all(e.dst_node_id is None for e in out)
    # One row per store, however many edges use it
    assert store.data_stores.for_project(pid) == [ACCTDAT, ACCOUNT]
    assert [e.op for e in store.edges.accessing(pid, ACCOUNT)] == ["read", "update"]
    assert store.edges.counts(pid).by_kind == {"ACCESSES": 4}


def test_replacing_edges_drops_stores_nothing_uses(store: Store) -> None:
    pid = seed_cobol(store)
    store.edges.replace_all(pid, [access(ACCOUNT, "read"), access(ACCTDAT, "read")])
    store.edges.replace_all(pid, [access(ACCTDAT, "read")])
    assert store.data_stores.for_project(pid) == [ACCTDAT]
    store.edges.replace_all(pid, [])
    assert store.data_stores.for_project(pid) == []


def test_stores_are_separate_per_project(store: Store) -> None:
    pid = seed_cobol(store)
    store.edges.replace_all(pid, [access(ACCOUNT, "read")])
    other = store.projects.create("other", "/other").id
    assert store.data_stores.for_project(other) == []
    assert store.edges.accessing(other, ACCOUNT) == []


@pytest.mark.parametrize(
    "edge",
    [
        access(ACCOUNT, None),  # ACCESSES needs an op
        access(ACCOUNT, "peek"),  # unknown op
        access(None, "read", "exact"),  # exact without a target
        access(ACCOUNT, "read", "unresolved"),  # unresolved with a target
        EdgeInput(
            "CALLS",
            "A.cbl::A",
            None,
            "ACCOUNT",
            3,
            "exact",
            "r",
            dst_store=ACCOUNT,
        ),  # only ACCESSES may point at a store
        EdgeInput(
            "ACCESSES",
            "A.cbl::A",
            "CPY.cpy::CPY",
            "CPY",
            3,
            "exact",
            "r",
            op="read",
        ),  # ACCESSES never points at a unit
        EdgeInput(
            "CALLS", "A.cbl::A", "CPY.cpy::CPY", "X", 3, "exact", "r", op="read"
        ),  # op only on ACCESSES
    ],
)
def test_inconsistent_edges_are_rejected_and_nothing_is_replaced(
    store: Store, edge: EdgeInput
) -> None:
    pid = seed_cobol(store)
    good = access(ACCOUNT, "read")
    store.edges.replace_all(pid, [good])
    with pytest.raises(StoreError), store.transaction():
        store.edges.replace_all(pid, [good, edge])
    assert store.edges.counts(pid).total == 1
    assert store.data_stores.for_project(pid) == [ACCOUNT]


def test_deleting_a_file_removes_its_accesses(store: Store) -> None:
    pid = seed_cobol(store)
    store.edges.replace_all(pid, [access(ACCOUNT, "read")])
    store.files.delete(pid, "A.cbl")
    assert store.edges.counts(pid).total == 0


# --- upgrading a v3 database ------------------------------------------------------


def _v3_with_python_graph(db: Path) -> None:
    conn = sqlite3.connect(db, isolation_level=None)
    conn.execute("PRAGMA foreign_keys = ON")
    migrate(conn, db, load_migrations()[:3], backup=False)
    conn.executescript(
        """
        INSERT INTO projects VALUES (1, 'p', '/p', '', 't');
        INSERT INTO source_files (id, project_id, path, language, sha256)
            VALUES (1, 1, 'a.py', 'python', 'h');
        INSERT INTO entities (id, project_id, file_id, node_id, kind, name,
            qualified_name, parent_id, start_line, end_line, signature, docstring,
            decorators_json)
        VALUES (7, 1, 1, 'a.py::a', 'module', 'a', 'a', NULL, 1, 9, NULL, 'doc',
                '[]'),
               (8, 1, 1, 'a.py::a.f', 'function', 'f', 'a.f', 7, 2, 3, 'f()',
                NULL, '["cache"]');
        INSERT INTO edges (id, project_id, kind, src_entity_id, dst_entity_id,
            dst_ref, line, resolution, reason, candidates_json)
        VALUES (3, 1, 'DEFINES', 7, 8, 'a.f', 2, 'exact', 'containment', '[]'),
               (4, 1, 'CALLS', 8, NULL, 'x.y', 3, 'unresolved', 'ambiguous',
                '["b::c"]');
        """
    )
    conn.close()


def _rows(db: Path, sql: str) -> list[tuple[object, ...]]:
    conn = sqlite3.connect(db)
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


def test_v3_database_upgrades_and_keeps_every_entity_and_edge(tmp_path: Path) -> None:
    db = tmp_path / "state.db"
    _v3_with_python_graph(db)
    entities = (
        "SELECT id, node_id, kind, parent_id, signature, docstring, "
        "decorators_json FROM entities ORDER BY id"
    )
    edges = (
        "SELECT id, kind, src_entity_id, dst_entity_id, dst_ref, resolution, "
        "reason, candidates_json FROM edges ORDER BY id"
    )
    before = (_rows(db, entities), _rows(db, edges))

    s = SqliteStore.open(db, backup=False)
    try:
        assert s.migration_report.to_version == 8  # type: ignore[attr-defined]
        f = s.entities.get_by_node_id(1, "a.py::a.f")
        assert f is not None and f.spelling is None
        assert [e.dst_ref for e in s.edges.outgoing(1, "a.py::a.f")] == ["x.y"]
    finally:
        s.close()

    assert (_rows(db, entities), _rows(db, edges)) == before
    # Foreign keys still point at the rebuilt tables
    assert _rows(db, "PRAGMA foreign_key_check") == []
    fk_targets = {r[2] for r in _rows(db, "PRAGMA foreign_key_list(edges)")}
    assert fk_targets == {"entities", "projects", "data_stores"}
    parent = {r[2] for r in _rows(db, "PRAGMA foreign_key_list(entities)")}
    assert parent == {"entities", "projects", "source_files"}


def test_upgrade_keeps_the_cascades(tmp_path: Path) -> None:
    db = tmp_path / "state.db"
    _v3_with_python_graph(db)
    SqliteStore.open(db, backup=False).close()
    conn = sqlite3.connect(db)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("DELETE FROM source_files WHERE id = 1")
    conn.commit()
    counts = [
        conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        for t in ("entities", "edges")
    ]
    conn.close()
    assert counts == [0, 0]


def test_upgrade_recreates_the_indexes(tmp_path: Path) -> None:
    db = tmp_path / "state.db"
    _v3_with_python_graph(db)
    v3 = {
        r[0]
        for r in _rows(
            db,
            "SELECT name FROM sqlite_master WHERE type = 'index' AND tbl_name IN "
            "('entities', 'edges') AND name NOT LIKE 'sqlite_%'",
        )
    }
    SqliteStore.open(db, backup=False).close()
    v4 = {
        r[0]
        for r in _rows(
            db,
            "SELECT name FROM sqlite_master WHERE type = 'index' AND tbl_name IN "
            "('entities', 'edges') AND name NOT LIKE 'sqlite_%'",
        )
    }
    assert v3 <= v4
    assert "idx_edges_dst_store" in v4
