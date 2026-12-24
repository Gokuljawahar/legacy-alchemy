"""The SQLite connection for the workflow's LangGraph checkpoints (task 17),
and each run's agent-call count and limit.

The workflow keeps its checkpoints in their own file, `workflow.db`, beside
`state.db`. Only `store/` opens SQL connections (R3.4), so the workflow gets
its connection here, and the error class its retry policy waits on.

The call count lives in the same file as the checkpoints of the run it
belongs to, so it is kept, and lost, with them. It is committed before an
agent starts: a process killed during the call has counted it.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from legacy_alchemy.store.sqlite import BUSY_TIMEOUT_MS

CHECKPOINT_DB = "workflow.db"
#: each `legacy-alchemy run` that starts anew is thread specs-1, specs-2, ...
THREAD_PREFIX = "specs-"

#: A store error worth retrying: the database was busy or locked.
TransientStoreError = sqlite3.OperationalError

_BUDGET_TABLE = """
CREATE TABLE IF NOT EXISTS la_call_budget (
    thread    TEXT PRIMARY KEY,
    max_calls INTEGER CHECK (max_calls IS NULL OR max_calls >= 1),
    calls     INTEGER NOT NULL DEFAULT 0 CHECK (calls >= 0)
)
"""


def checkpoint_connection(path: Path) -> sqlite3.Connection:
    """A connection LangGraph's SqliteSaver may use from several threads."""
    conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    return conn


def latest_modules(legacy_dir: Path) -> dict[str, dict[str, Any]]:
    """Each module's progress in the newest workflow run: {} before the first
    run. Reads the last checkpoint and takes no lock, so it never waits for a
    run that is working."""
    path = legacy_dir / CHECKPOINT_DB
    if not path.exists():
        return {}
    from langgraph.checkpoint.sqlite import SqliteSaver

    conn = checkpoint_connection(path)
    try:
        saver = SqliteSaver(conn)
        newest: Any = None
        n = 1
        while True:
            config: Any = {"configurable": {"thread_id": f"{THREAD_PREFIX}{n}"}}
            checkpoint = saver.get(config)
            if checkpoint is None:
                break
            newest, n = checkpoint, n + 1
    finally:
        conn.close()
    if newest is None:
        return {}
    return dict(newest.get("channel_values", {}).get("modules", {}))


@dataclass(frozen=True)
class Budget:
    calls: int
    #: None: no limit
    max_calls: int | None

    @property
    def reached(self) -> bool:
        return self.max_calls is not None and self.calls >= self.max_calls


class CallBudget:
    """Agent calls per workflow thread. Each method opens its own short
    connection, so worker threads may use one instance at once."""

    def __init__(self, path: Path) -> None:
        self.path = path
        with self._connect() as conn:
            conn.execute(_BUDGET_TABLE)

    def _connect(self) -> _Connection:
        return _Connection(checkpoint_connection(self.path))

    def get(self, thread: str) -> Budget:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT calls, max_calls FROM la_call_budget WHERE thread = ?",
                (thread,),
            ).fetchone()
        return Budget(0, None) if row is None else Budget(int(row[0]), row[1])

    def start(self, thread: str, max_calls: int | None) -> None:
        """A new thread: no calls yet."""
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO la_call_budget (thread, max_calls, calls) VALUES (?, ?, 0)"
                " ON CONFLICT (thread) DO UPDATE SET max_calls = excluded.max_calls,"
                " calls = 0",
                (thread, max_calls),
            )

    def set_limit(self, thread: str, max_calls: int) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO la_call_budget (thread, max_calls) VALUES (?, ?)"
                " ON CONFLICT (thread) DO UPDATE SET max_calls = excluded.max_calls",
                (thread, max_calls),
            )

    def take(self, thread: str) -> bool:
        """Count one call, committed before returning, unless the limit is
        reached (False)."""
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT calls, max_calls FROM la_call_budget WHERE thread = ?",
                (thread,),
            ).fetchone()
            budget = Budget(0, None) if row is None else Budget(int(row[0]), row[1])
            if budget.reached:
                conn.execute("ROLLBACK")
                return False
            conn.execute(
                "INSERT INTO la_call_budget (thread, calls) VALUES (?, 1)"
                " ON CONFLICT (thread) DO UPDATE SET calls = calls + 1",
                (thread,),
            )
            conn.execute("COMMIT")
            return True


class _Connection:
    """Closes the connection on exit (sqlite3's own context manager does not)."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def __enter__(self) -> sqlite3.Connection:
        return self.conn

    def __exit__(self, *exc: object) -> None:
        if self.conn.in_transaction:
            self.conn.execute("ROLLBACK")
        self.conn.close()
