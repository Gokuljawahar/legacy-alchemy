"""SQLite sessions and workflow-history repositories."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from legacy_alchemy.store import Store, StoreError, TaskStatus, open_store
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
    state = SqliteStore.open(db, clock=Clock())
    yield state
    state.close()


def count(db: Path, table: str) -> int:
    connection = sqlite3.connect(db)
    try:
        return int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
    finally:
        connection.close()


def test_leaving_the_block_commits(db: Path) -> None:
    with open_store(db) as state:
        state.projects.create("demo", "/repo")
    assert count(db, "projects") == 1


def test_an_exception_rolls_back_and_propagates(db: Path) -> None:
    with pytest.raises(RuntimeError, match="boom"), open_store(db) as state:
        state.projects.create("demo", "/repo")
        raise RuntimeError("boom")
    assert count(db, "projects") == 0


def test_the_connection_is_closed_after_the_block_even_on_error(db: Path) -> None:
    state = open_store(db)
    with pytest.raises(RuntimeError), state:
        raise RuntimeError("x")
    with pytest.raises(sqlite3.ProgrammingError):
        state.projects.get(1)
    state.close()


def test_uncommitted_writes_are_invisible_to_other_connections(db: Path) -> None:
    with open_store(db) as state:
        state.projects.create("demo", "/repo")
        assert count(db, "projects") == 0
        state.commit()
        assert count(db, "projects") == 1
        state.projects.create("other", "/other")
        state.rollback()
    assert count(db, "projects") == 1


def test_a_failed_savepoint_undoes_only_its_own_writes(store: Store, db: Path) -> None:
    store.projects.create("kept", "/kept")
    with pytest.raises(StoreError), store.transaction():
        store.projects.create("undone", "/undone")
        store.projects.create("dup", "/kept")
    with store.transaction(), store.transaction():
        store.projects.create("nested", "/nested")
    store.commit()
    connection = sqlite3.connect(db)
    names = [
        row[0] for row in connection.execute("SELECT name FROM projects ORDER BY id")
    ]
    connection.close()
    assert names == ["kept", "nested"]


def test_sqlite_exposes_no_legacy_code_graph_repositories(store: Store) -> None:
    for name in (
        "files",
        "entities",
        "edges",
        "data_stores",
        "dependencies",
        "graph_state",
    ):
        assert not hasattr(store, name)


def test_foreign_keys_are_enforced(store: Store) -> None:
    with pytest.raises(StoreError):
        store.runs.start(999, "explainer", "ExplainRequest@1", {})


def test_projects(store: Store) -> None:
    project = store.projects.create("demo", "/repo", "src")
    assert (project.name, project.root_path, project.source_root) == (
        "demo",
        "/repo",
        "src",
    )
    assert (
        store.projects.get(project.id) == project == store.projects.get_by_root("/repo")
    )
    assert store.projects.ensure("demo", "/repo", "src") == project
    moved = store.projects.ensure("demo", "/repo", "lib")
    assert (moved.id, moved.source_root) == (project.id, "lib")
    with pytest.raises(StoreError, match="already exists"):
        store.projects.create("again", "/repo")
    assert store.projects.get(42) is None


def test_tasks_and_dependencies(store: Store) -> None:
    project_id = store.projects.create("demo", "/repo").id
    low = store.tasks.create(project_id, "rename", "rename", scope={"files": ["a.py"]})
    high = store.tasks.create(
        project_id, "extract", "extract", priority=5, plan={"steps": [1]}
    )
    assert low.status is TaskStatus.PROPOSED and low.scope == {"files": ["a.py"]}
    assert [task.id for task in store.tasks.for_project(project_id)] == [
        high.id,
        low.id,
    ]
    store.tasks.add_dependency(high.id, low.id)
    store.tasks.add_dependency(high.id, low.id)
    assert store.tasks.dependencies(high.id) == [low.id]
    assert store.tasks.dependents(low.id) == [high.id]
    assert store.tasks.for_project(project_id, TaskStatus.APPROVED) == []
    with pytest.raises(StoreError):
        store.tasks.add_dependency(low.id, low.id)
    with pytest.raises(StoreError):
        store.tasks.add_dependency(low.id, 999)


def test_runs_record_inputs_outputs_and_the_handoff_chain(store: Store) -> None:
    project_id = store.projects.create("demo", "/repo").id
    root = store.runs.start(
        project_id, "orchestrator", "UserRequest@1", {"text": "how?"}
    )
    child = store.runs.start(
        project_id,
        "explainer",
        "ExplainRequest@1",
        {"q": "how?"},
        parent_run_id=root.id,
        lens="qa_engineer",
        graph_generation=12,
    )
    leaf = store.runs.start(
        project_id, "verifier", "VerifyRequest@1", {}, parent_run_id=child.id
    )
    done = store.runs.finish(child.id, "succeeded", {"answer_md": "x", "claims": []})
    assert done.status == "succeeded" and done.output == {
        "answer_md": "x",
        "claims": [],
    }
    assert done.graph_generation == 12
    assert done.finished_at is not None and done.input == {"q": "how?"}
    assert [run.id for run in store.runs.children(root.id)] == [child.id]
    assert [run.id for run in store.runs.ancestors(leaf.id)] == [child.id, root.id]
    assert [
        run.agent for run in store.runs.for_project(project_id, status="started")
    ] == ["orchestrator", "verifier"]
    assert [
        run.id for run in store.runs.for_project(project_id, agent="explainer")
    ] == [child.id]
    with pytest.raises(StoreError, match="already succeeded"):
        store.runs.finish(child.id, "failed")
    with pytest.raises(StoreError, match="finished with"):
        store.runs.finish(leaf.id, "started")
    with pytest.raises(StoreError, match="No run"):
        store.runs.finish(999, "failed")
    with pytest.raises(StoreError):
        store.runs.start(project_id, "x", "c", {}, parent_run_id=999)


def test_decisions(store: Store) -> None:
    project_id = store.projects.create("demo", "/repo").id
    task = store.tasks.create(project_id, "t", "rename")
    store.decisions.add(project_id, "note", "first", author="me")
    decision = store.decisions.add(project_id, "risk", "may break", task_id=task.id)
    assert (decision.kind, decision.body, decision.task_id) == (
        "risk",
        "may break",
        task.id,
    )
    assert [item.body for item in store.decisions.for_project(project_id)] == [
        "first",
        "may break",
    ]
    assert [
        item.body for item in store.decisions.for_project(project_id, kind="risk")
    ] == ["may break"]
    assert [
        item.body for item in store.decisions.for_project(project_id, task_id=task.id)
    ] == ["may break"]
    with pytest.raises(StoreError):
        store.decisions.add(project_id, "gossip", "x")  # type: ignore[arg-type]


def test_timestamps_come_from_the_injected_clock(store: Store) -> None:
    project = store.projects.create("demo", "/repo")
    assert project.created_at == "2026-01-01T00:00:01+00:00"
