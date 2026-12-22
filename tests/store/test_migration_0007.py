"""Migration 0007: an UPDATE cannot make a review's run its spec's run (R6.5).

Migration 0006 refused only an INSERT of such a review.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from legacy_alchemy.store import open_store

from .test_migration_0006 import add_spec, review, v5_with_data


@pytest.fixture
def conn(tmp_path: Path) -> sqlite3.Connection:
    db = tmp_path / "state.db"
    v5_with_data(db)
    open_store(db).close()
    c = sqlite3.connect(db, isolation_level=None)
    c.execute("PRAGMA foreign_keys = ON")
    c.execute(
        "INSERT INTO agent_runs (id, project_id, agent, contract, input_json, status, "
        "started_at) VALUES (3, 1, 'reviewer', 'reviewer-input@1', '{}', "
        "'succeeded', 'now')"
    )
    add_spec(c, 1, run_id=1, attempt=1)
    review(c, 1, run_id=2, verdict="accept")
    yield c  # type: ignore[misc]
    c.close()


def test_a_review_cannot_be_moved_to_the_specs_run(conn: sqlite3.Connection) -> None:
    with pytest.raises(
        sqlite3.IntegrityError, match="may not review the spec it wrote"
    ):
        conn.execute("UPDATE reviews SET run_id = 1 WHERE spec_id = 1")


def test_a_spec_cannot_take_the_run_of_its_review(conn: sqlite3.Connection) -> None:
    with pytest.raises(
        sqlite3.IntegrityError, match="may not review the spec it wrote"
    ):
        conn.execute("UPDATE specs SET run_id = 2 WHERE id = 1")


def test_other_updates_still_work(conn: sqlite3.Connection) -> None:
    conn.execute("UPDATE reviews SET run_id = 3 WHERE spec_id = 1")
    conn.execute("UPDATE specs SET status = 'accepted' WHERE id = 1")
    assert conn.execute("SELECT run_id FROM reviews").fetchall() == [(3,)]
