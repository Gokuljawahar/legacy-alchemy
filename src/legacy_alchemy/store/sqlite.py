"""SQLite store: one connection, one session transaction, the repositories.

A `with` block is a session. It opens a transaction on entry, commits when the
block ends normally, rolls back when it raises, and always closes the
connection (R3.5). Inside a session, `transaction()` nests as a savepoint so a
step can fail without losing the rest.
"""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType

from legacy_alchemy.store.migrate import MigrationReport, migrate
from legacy_alchemy.store.models import StoreError
from legacy_alchemy.store.repos import (
    SqliteDataStores,
    SqliteDecisions,
    SqliteDependencies,
    SqliteEdges,
    SqliteEntities,
    SqliteFiles,
    SqliteGraphState,
    SqliteMemory,
    SqliteProjects,
    SqliteRuns,
    SqliteSpecs,
    SqliteTasks,
)

MIN_SQLITE = (3, 24, 0)  # upsert (ON CONFLICT DO UPDATE)
BUSY_TIMEOUT_MS = 5000


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def enable_wal(
    conn: sqlite3.Connection, timeout_s: float = BUSY_TIMEOUT_MS / 1000
) -> None:
    """Switch the database to WAL mode, waiting out other connections.

    Changing the journal mode needs an exclusive lock. Measured with SQLite
    3.46: while another connection holds a read lock or an exclusive lock, the
    switch waits for the busy timeout as usual; while another connection holds
    a write lock (an open BEGIN IMMEDIATE transaction, as during another
    process's migration), it fails at once with "database is locked" and does
    not wait. So several processes opening a new database together fail without
    this retry. WAL is persistent: once set, reading the mode needs no lock and
    nothing is retried.
    """
    deadline = time.monotonic() + timeout_s
    delay = 0.005
    while True:
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        if str(mode).lower() == "wal":
            return
        try:
            conn.execute("PRAGMA journal_mode = WAL")
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc) or time.monotonic() >= deadline:
                raise
            time.sleep(delay)
            delay = min(delay * 2, 0.2)


class SqliteStore:
    def __init__(
        self,
        conn: sqlite3.Connection,
        clock: Callable[[], str] = _utc_now,
        report: MigrationReport | None = None,
    ) -> None:
        self._conn = conn
        self.migration_report = report
        self._depth = 0
        self._closed = False
        self.projects = SqliteProjects(conn, clock)
        self.files = SqliteFiles(conn, clock)
        self.entities = SqliteEntities(conn, clock)
        self.edges = SqliteEdges(conn, clock)
        self.data_stores = SqliteDataStores(conn, clock)
        self.dependencies = SqliteDependencies(conn, clock)
        self.graph_state = SqliteGraphState(conn, clock)
        self.tasks = SqliteTasks(conn, clock)
        self.runs = SqliteRuns(conn, clock)
        self.decisions = SqliteDecisions(conn, clock)
        self.specs = SqliteSpecs(conn, clock)
        self.memory = SqliteMemory(conn, clock)

    @classmethod
    def open(
        cls,
        path: Path | str,
        *,
        migrate_schema: bool = True,
        backup: bool = True,
        clock: Callable[[], str] = _utc_now,
    ) -> SqliteStore:
        """Open (creating if needed) and migrate the database at *path*.

        The returned store has an open session transaction; use it as a context
        manager, or call `commit()` and `close()`.
        """
        if sqlite3.sqlite_version_info < MIN_SQLITE:
            raise StoreError(
                f"SQLite {sqlite3.sqlite_version} is too old; 3.24 or newer is required"
            )
        in_memory = str(path) == ":memory:"
        db_path = None if in_memory else Path(path)
        conn = sqlite3.connect(str(path), isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
            conn.execute("PRAGMA foreign_keys = ON")
            if not in_memory:
                enable_wal(conn)
            report = migrate(conn, db_path, backup=backup) if migrate_schema else None
            conn.execute("BEGIN")
        except BaseException:
            conn.close()
            raise
        return cls(conn, clock, report)

    # -- session ------------------------------------------------------------

    def __enter__(self) -> SqliteStore:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        try:
            if exc_type is None:
                self.commit()
            else:
                self.rollback()
        finally:
            self.close()

    def commit(self) -> None:
        """Make the session's writes durable and start a new session transaction."""
        self._conn.execute("COMMIT")
        self._conn.execute("BEGIN")

    def rollback(self) -> None:
        self._conn.execute("ROLLBACK")
        self._conn.execute("BEGIN")

    def begin_write(self) -> None:
        """Commit the session, then start one that holds the write lock now.

        In WAL mode a session that read first and writes later fails at once
        with "database is locked" when another connection committed in
        between; it does not wait. Taking the lock first makes it wait (busy
        timeout) instead. Use it before the writes of a step that runs beside
        others."""
        self._conn.execute("COMMIT")
        self._conn.execute("BEGIN IMMEDIATE")

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
        finally:
            self._conn.close()

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """A savepoint: on error its writes are undone and the error propagates."""
        self._depth += 1
        name = f"sp_{self._depth}"
        self._conn.execute(f"SAVEPOINT {name}")
        try:
            yield
        except BaseException:
            self._conn.execute(f"ROLLBACK TO {name}")
            self._conn.execute(f"RELEASE {name}")
            raise
        else:
            self._conn.execute(f"RELEASE {name}")
        finally:
            self._depth -= 1
