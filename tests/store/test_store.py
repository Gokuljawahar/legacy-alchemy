"""Store sessions and the seven repositories."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from legacy_alchemy.store import Store, StoreError, TaskStatus, open_store
from legacy_alchemy.store.models import EdgeInput, EntityInput, FileInput
from legacy_alchemy.store.sqlite import SqliteStore


class Clock:
    """Deterministic timestamps."""

    def __init__(self) -> None:
        self.n = 0

    def __call__(self) -> str:
        self.n += 1
        return f"2026-01-01T00:00:{self.n:02d}+00:00"


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "state.db"


@pytest.fixture
def store(db: Path) -> Iterator[Store]:
    s = SqliteStore.open(db, clock=Clock())
    yield s
    s.close()


def count(db: Path, table: str) -> int:
    c = sqlite3.connect(db)
    try:
        return int(c.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
    finally:
        c.close()


def seed(store: Store) -> tuple[int, int]:
    """A project with one file holding a module, a class and a method."""
    p = store.projects.create("demo", "/repo", "src")
    f = store.files.upsert(p.id, FileInput("a.py", "python", "h1", lines=10))
    store.entities.replace_for_file(
        p.id,
        f.id,
        [
            EntityInput("a.py::a", "module", "a", "a", 1, 10),
            EntityInput("a.py::a.C", "class", "C", "a.C", 2, 9, "a.py::a"),
            EntityInput("a.py::a.C.m", "method", "m", "a.C.m", 3, 4, "a.py::a.C"),
        ],
    )
    return p.id, f.id


# --- sessions --------------------------------------------------------------------


def test_leaving_the_block_commits(db: Path) -> None:
    with open_store(db) as s:
        s.projects.create("demo", "/repo")
    assert count(db, "projects") == 1


def test_an_exception_rolls_back_and_propagates(db: Path) -> None:
    with pytest.raises(RuntimeError, match="boom"), open_store(db) as s:
        s.projects.create("demo", "/repo")
        raise RuntimeError("boom")
    assert count(db, "projects") == 0


def test_the_connection_is_closed_after_the_block_even_on_error(db: Path) -> None:
    s = open_store(db)
    with pytest.raises(RuntimeError), s:
        raise RuntimeError("x")
    with pytest.raises(sqlite3.ProgrammingError):
        s.projects.get(1)
    s.close()  # closing twice is harmless


def test_uncommitted_writes_are_invisible_to_other_connections(db: Path) -> None:
    with open_store(db) as s:
        s.projects.create("demo", "/repo")
        assert count(db, "projects") == 0
        s.commit()
        assert count(db, "projects") == 1
        s.projects.create("other", "/other")
        s.rollback()
    assert count(db, "projects") == 1


def test_a_failed_savepoint_undoes_only_its_own_writes(store: Store, db: Path) -> None:
    store.projects.create("kept", "/kept")
    with pytest.raises(StoreError), store.transaction():
        store.projects.create("undone", "/undone")
        store.projects.create("dup", "/kept")  # unique root_path -> StoreError
    with store.transaction(), store.transaction():
        store.projects.create("nested", "/nested")
    store.commit()
    c = sqlite3.connect(db)
    names = [r[0] for r in c.execute("SELECT name FROM projects ORDER BY id")]
    c.close()
    assert names == ["kept", "nested"]


def test_foreign_keys_are_enforced(store: Store) -> None:
    with pytest.raises(StoreError):
        store.files.upsert(999, FileInput("a.py", "python", "h"))
    with pytest.raises(StoreError):
        store.runs.start(999, "explainer", "ExplainRequest@1", {})


# --- projects and files ------------------------------------------------------------


def test_projects(store: Store) -> None:
    p = store.projects.create("demo", "/repo", "src")
    assert (p.name, p.root_path, p.source_root) == ("demo", "/repo", "src")
    assert store.projects.get(p.id) == p == store.projects.get_by_root("/repo")
    assert store.projects.ensure("demo", "/repo", "src") == p
    moved = store.projects.ensure("demo", "/repo", "lib")
    assert (moved.id, moved.source_root) == (p.id, "lib")
    with pytest.raises(StoreError, match="already exists"):
        store.projects.create("again", "/repo")
    assert store.projects.get(42) is None


def test_files_upsert_hashes_and_partial(store: Store) -> None:
    pid = store.projects.create("demo", "/repo").id
    store.files.upsert(pid, FileInput("b.py", "python", "h1"))
    diag = ({"path": "a.py", "line": 3, "message": "SyntaxError: x"},)
    first = store.files.upsert(
        pid, FileInput("a.py", "python", "h2", 5, 40, "python", "1", "partial", diag)
    )
    assert first.diagnostics == diag and first.parse_status == "partial"
    again = store.files.upsert(pid, FileInput("a.py", "python", "h3"))
    assert again.id == first.id and again.sha256 == "h3"
    assert again.parse_status == "parsed" and again.diagnostics == ()
    store.files.upsert(pid, FileInput("c.py", "python", "h4", parse_status="partial"))
    assert store.files.hashes(pid) == {"a.py": "h3", "b.py": "h1", "c.py": "h4"}
    assert [f.path for f in store.files.for_project(pid)] == ["a.py", "b.py", "c.py"]
    assert [f.path for f in store.files.partial(pid)] == ["c.py"]
    assert store.files.delete(pid, "b.py") is True
    assert store.files.delete(pid, "b.py") is False


def test_invalid_parse_status_is_rejected(store: Store) -> None:
    pid = store.projects.create("demo", "/repo").id
    with pytest.raises(StoreError):
        store.files.upsert(pid, FileInput("a.py", "python", "h", parse_status="maybe"))  # type: ignore[arg-type]


# --- entities --------------------------------------------------------------------


def test_entities_replace_and_read(store: Store) -> None:
    pid, fid = seed(store)
    method = store.entities.get_by_node_id(pid, "a.py::a.C.m")
    cls = store.entities.get_by_node_id(pid, "a.py::a.C")
    assert method is not None and cls is not None
    assert (method.path, method.kind, method.parent_id) == ("a.py", "method", cls.id)
    assert [e.node_id for e in store.entities.list_for_file(fid)] == [
        "a.py::a",
        "a.py::a.C",
        "a.py::a.C.m",
    ]
    store.entities.replace_for_file(
        pid, fid, [EntityInput("a.py::a", "module", "a", "a", 1, 3)]
    )
    assert [e.node_id for e in store.entities.list_for_file(fid)] == ["a.py::a"]
    assert store.entities.counts(pid).by_kind == {"module": 1}


def test_entities_need_their_parent_first(store: Store) -> None:
    pid = store.projects.create("demo", "/repo").id
    fid = store.files.upsert(pid, FileInput("a.py", "python", "h")).id
    with pytest.raises(StoreError, match="parent"):
        store.entities.replace_for_file(
            pid,
            fid,
            [EntityInput("a.py::a.f", "function", "f", "a.f", 1, 2, "a.py::a")],
        )


def test_entities_reject_bad_spans_kinds_and_foreign_files(store: Store) -> None:
    pid = store.projects.create("demo", "/repo").id
    other = store.projects.create("other", "/other").id
    fid = store.files.upsert(pid, FileInput("a.py", "python", "h")).id
    with pytest.raises(StoreError):
        store.entities.replace_for_file(
            pid, fid, [EntityInput("x", "module", "a", "a", 5, 2)]
        )
    # Unit kinds are open since schema v4 (COBOL paragraphs, PowerBuilder
    # events ...); only an empty kind is refused.
    with pytest.raises(StoreError):
        store.entities.replace_for_file(
            pid, fid, [EntityInput("x", "", "a", "a", 1, 1)]
        )
    with pytest.raises(StoreError, match="does not belong"):
        store.entities.replace_for_file(other, fid, [])


def test_find_matches_text_literally_and_ranks_exact_names_first(store: Store) -> None:
    pid = store.projects.create("demo", "/repo").id
    fid = store.files.upsert(pid, FileInput("m.py", "python", "h")).id
    store.entities.replace_for_file(
        pid,
        fid,
        [
            EntityInput("m.py::m", "module", "m", "m", 1, 20),
            EntityInput(
                "m.py::m.get_user_by_id",
                "function",
                "get_user_by_id",
                "m.get_user_by_id",
                1,
                2,
                "m.py::m",
            ),
            EntityInput(
                "m.py::m.get_user",
                "function",
                "get_user",
                "m.get_user",
                3,
                4,
                "m.py::m",
            ),
            EntityInput(
                "m.py::m.getXuser",
                "function",
                "getXuser",
                "m.getXuser",
                5,
                6,
                "m.py::m",
            ),
            EntityInput("m.py::m.User", "class", "User", "m.User", 7, 8, "m.py::m"),
            EntityInput("m.py::m.pct", "function", "pct", "m.pct", 9, 10, "m.py::m"),
        ],
    )
    found = [e.name for e in store.entities.find(pid, "get_user")]
    assert found == ["get_user", "get_user_by_id"], "'_' must not act as a wildcard"
    assert [e.name for e in store.entities.find(pid, "100%")] == []
    assert [e.name for e in store.entities.find(pid, "user", kinds=["class"])] == [
        "User"
    ]
    assert len(store.entities.find(pid, "", limit=2)) == 2
    assert store.entities.find(pid, "'; DROP TABLE entities; --") == []
    assert store.entities.counts(pid).total == 6


# --- edges -----------------------------------------------------------------------


def test_edges_replace_and_query(store: Store) -> None:
    pid, _ = seed(store)
    store.edges.replace_all(
        pid,
        [
            EdgeInput("CALLS", "a.py::a.C.m", "a.py::a.C", "C", 3, "exact", "scope"),
            EdgeInput(
                "CALLS",
                "a.py::a.C.m",
                None,
                "obj.save",
                4,
                "unresolved",
                "ambiguous-method",
                ("x::y", "x::z"),
            ),
            EdgeInput(
                "CALLS",
                "a.py::a",
                "a.py::a.C.m",
                "C.m",
                9,
                "heuristic",
                "may-be-overridden",
                ("b.py::b.D.m",),
            ),
        ],
    )
    out = store.edges.outgoing(pid, "a.py::a.C.m")
    assert [(e.dst_node_id, e.dst_ref, e.resolution) for e in out] == [
        ("a.py::a.C", "C", "exact"),
        (None, "obj.save", "unresolved"),
    ]
    assert out[1].candidates == ("x::y", "x::z")
    into = store.edges.incoming(pid, "a.py::a.C.m", "CALLS")
    assert [(e.src_node_id, e.reason, e.candidates) for e in into] == [
        ("a.py::a", "may-be-overridden", ("b.py::b.D.m",))
    ]
    assert [e.dst_ref for e in store.edges.unresolved(pid, "ambiguous-method")] == [
        "obj.save"
    ]
    assert store.edges.counts(pid).by_kind == {"CALLS": 3}
    store.edges.replace_all(pid, [])
    assert store.edges.counts(pid).total == 0


@pytest.mark.parametrize(
    ("edge", "match"),
    [
        (
            EdgeInput("CALLS", "a.py::nope", None, "x", 1, "unresolved", "r"),
            "not an entity",
        ),
        (
            EdgeInput("CALLS", "a.py::a", "a.py::nope", "x", 1, "exact", "r"),
            "not an entity",
        ),
        (
            EdgeInput("CALLS", "a.py::a", "a.py::a.C", "x", 1, "unresolved", "r"),
            "Cannot store",
        ),
        (EdgeInput("CALLS", "a.py::a", None, "x", 1, "exact", "r"), "Cannot store"),
        (
            EdgeInput("LINKS", "a.py::a", None, "x", 1, "unresolved", "r"),
            "Cannot store",
        ),  # type: ignore[arg-type]
    ],
)
def test_invalid_edges_are_rejected_and_nothing_is_replaced(
    store: Store, edge: EdgeInput, match: str
) -> None:
    pid, _ = seed(store)
    good = EdgeInput("CALLS", "a.py::a.C.m", "a.py::a.C", "C", 3, "exact", "scope")
    store.edges.replace_all(pid, [good])
    with pytest.raises(StoreError, match=match), store.transaction():
        store.edges.replace_all(pid, [good, edge])
    assert store.edges.counts(pid).total == 1


def test_deleting_a_file_removes_its_entities_edges_and_dependencies(
    store: Store, db: Path
) -> None:
    pid, fid = seed(store)
    other = store.files.upsert(pid, FileInput("b.py", "python", "h"))
    store.entities.replace_for_file(
        pid, other.id, [EntityInput("b.py::b", "module", "b", "b", 1, 1)]
    )
    store.edges.replace_all(
        pid,
        [
            EdgeInput("CALLS", "b.py::b", "a.py::a.C.m", "m", 1, "exact", "scope"),
            EdgeInput("CALLS", "a.py::a.C.m", "b.py::b", "b", 3, "exact", "scope"),
        ],
    )
    store.files.delete(pid, "a.py")
    store.commit()
    assert count(db, "entities") == 1
    assert count(db, "edges") == 0, "edges into and out of the deleted file are gone"


# --- tasks, runs, decisions ----------------------------------------------------


def test_tasks_and_dependencies(store: Store) -> None:
    pid = store.projects.create("demo", "/repo").id
    low = store.tasks.create(pid, "rename", "rename", scope={"files": ["a.py"]})
    high = store.tasks.create(
        pid, "extract", "extract", priority=5, plan={"steps": [1]}
    )
    assert low.status is TaskStatus.PROPOSED and low.scope == {"files": ["a.py"]}
    assert [t.id for t in store.tasks.for_project(pid)] == [high.id, low.id]
    store.tasks.add_dependency(high.id, low.id)
    store.tasks.add_dependency(high.id, low.id)  # idempotent
    assert store.tasks.dependencies(high.id) == [low.id]
    assert store.tasks.dependents(low.id) == [high.id]
    assert store.tasks.for_project(pid, TaskStatus.APPROVED) == []
    with pytest.raises(StoreError):
        store.tasks.add_dependency(low.id, low.id)
    with pytest.raises(StoreError):
        store.tasks.add_dependency(low.id, 999)


def test_runs_record_inputs_outputs_and_the_handoff_chain(store: Store) -> None:
    pid = store.projects.create("demo", "/repo").id
    root = store.runs.start(pid, "orchestrator", "UserRequest@1", {"text": "how?"})
    child = store.runs.start(
        pid,
        "explainer",
        "ExplainRequest@1",
        {"q": "how?"},
        parent_run_id=root.id,
        lens="qa_engineer",
    )
    leaf = store.runs.start(
        pid, "verifier", "VerifyRequest@1", {}, parent_run_id=child.id
    )
    done = store.runs.finish(child.id, "succeeded", {"answer_md": "x", "claims": []})
    assert done.status == "succeeded" and done.output == {
        "answer_md": "x",
        "claims": [],
    }
    assert done.finished_at is not None and done.input == {"q": "how?"}
    assert [r.id for r in store.runs.children(root.id)] == [child.id]
    assert [r.id for r in store.runs.ancestors(leaf.id)] == [child.id, root.id]
    assert [r.agent for r in store.runs.for_project(pid, status="started")] == [
        "orchestrator",
        "verifier",
    ]
    assert [r.id for r in store.runs.for_project(pid, agent="explainer")] == [child.id]
    with pytest.raises(StoreError, match="already succeeded"):
        store.runs.finish(child.id, "failed")
    with pytest.raises(StoreError, match="finished with"):
        store.runs.finish(leaf.id, "started")
    with pytest.raises(StoreError, match="No run"):
        store.runs.finish(999, "failed")
    with pytest.raises(StoreError):
        store.runs.start(pid, "x", "c", {}, parent_run_id=999)


def test_decisions(store: Store) -> None:
    pid = store.projects.create("demo", "/repo").id
    task = store.tasks.create(pid, "t", "rename")
    store.decisions.add(pid, "note", "first", author="me")
    d = store.decisions.add(pid, "risk", "may break", task_id=task.id)
    assert (d.kind, d.body, d.task_id) == ("risk", "may break", task.id)
    assert [x.body for x in store.decisions.for_project(pid)] == ["first", "may break"]
    assert [x.body for x in store.decisions.for_project(pid, kind="risk")] == [
        "may break"
    ]
    assert [x.body for x in store.decisions.for_project(pid, task_id=task.id)] == [
        "may break"
    ]
    with pytest.raises(StoreError):
        store.decisions.add(pid, "gossip", "x")  # type: ignore[arg-type]


def test_timestamps_come_from_the_injected_clock(store: Store) -> None:
    p = store.projects.create("demo", "/repo")
    assert p.created_at == "2026-01-01T00:00:01+00:00"
