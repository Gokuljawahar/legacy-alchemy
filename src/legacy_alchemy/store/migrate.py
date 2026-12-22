"""Versioned SQL migrations for the state database.

Rules (design.md section 4, R3.2):

- Migrations are `NNNN_name.sql` files, applied in order, each in one transaction
  together with its version bookkeeping. A failure rolls the whole migration back.
- The version lives in `meta.schema_version`, the key the legacy code already
  uses, and every applied migration is recorded in `schema_migrations` with a
  checksum. Editing a migration that was already applied is an error.
- A database created by the legacy code has a version but no `schema_migrations`
  table. Its versions are recorded as "adopted" without running them.
- Before the first migration of a run on an existing database, the database is
  copied to `<name>.bak-v<from>` with SQLite's online backup.
- A database newer than this code is refused, never downgraded.
- Migrations may be re-applied safely when they are idempotent (0001 and 0002
  are), which covers a legacy database whose version row lags its tables.
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path

MIGRATIONS_PACKAGE = "legacy_alchemy.store.migrations"
_NAME = re.compile(r"^(\d{4})_([a-z0-9_]+)\.sql$")


class MigrationError(Exception):
    """A migration could not be loaded or applied."""


class SchemaTooNew(MigrationError):
    """The database was written by a newer version of legacy-alchemy."""


class ChecksumMismatch(MigrationError):
    """A migration that was already applied has been edited."""


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    sql: str

    @property
    def checksum(self) -> str:
        return hashlib.sha256(self.sql.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class MigrationReport:
    from_version: int
    to_version: int
    applied: tuple[int, ...] = ()
    adopted: tuple[int, ...] = ()
    backup: Path | None = None


def load_migrations(package: str = MIGRATIONS_PACKAGE) -> list[Migration]:
    """The packaged migrations, ordered, with contiguous versions starting at 1."""
    found: list[Migration] = []
    for entry in resources.files(package).iterdir():
        match = _NAME.match(entry.name)
        if match is None:
            continue
        found.append(
            Migration(
                int(match.group(1)),
                match.group(2),
                entry.read_text(encoding="utf-8"),
            )
        )
    return _validated(sorted(found, key=lambda m: m.version))


def _validated(migrations: Sequence[Migration]) -> list[Migration]:
    versions = [m.version for m in migrations]
    if versions != list(range(1, len(versions) + 1)):
        raise MigrationError(
            f"Migration versions must be 1..N without gaps or repeats, got {versions}"
        )
    return list(migrations)


def split_statements(sql: str) -> Iterator[str]:
    """Split a script into complete statements (handles triggers and strings)."""
    buffer = ""
    for line in sql.splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            statement = buffer.strip()
            buffer = ""
            if any(
                part.strip() and not part.strip().startswith("--")
                for part in statement.splitlines()
            ):
                yield statement
    if buffer.strip() and not all(
        part.strip().startswith("--") or not part.strip()
        for part in buffer.splitlines()
    ):
        raise MigrationError(
            f"Incomplete SQL statement at end of script: {buffer.strip()[:80]!r}"
        )


def current_version(conn: sqlite3.Connection) -> int:
    """`meta.schema_version`, or 0 for a database that has none."""
    try:
        row = conn.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()
    except sqlite3.OperationalError:  # no meta table yet
        return 0
    return int(row[0]) if row else 0


def _backup_path(db_path: Path, version: int) -> Path:
    candidate = db_path.with_name(f"{db_path.name}.bak-v{version}")
    n = 1
    while candidate.exists():
        n += 1
        candidate = db_path.with_name(f"{db_path.name}.bak-v{version}.{n}")
    return candidate


def _backup(db_path: Path, version: int) -> Path:
    """Copy the committed database (WAL included) with SQLite's backup API."""
    target = _backup_path(db_path, version)
    source = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    dest = sqlite3.connect(target)
    try:
        source.backup(dest)
    finally:
        dest.close()
        source.close()
    return target


def _rollback(conn: sqlite3.Connection) -> None:
    """Roll back if a transaction is still open (a script may have ended it)."""
    if conn.in_transaction:
        conn.execute("ROLLBACK")


def _now() -> str:
    return datetime.now(UTC).isoformat()


def migrate(
    conn: sqlite3.Connection,
    db_path: Path | None = None,
    migrations: Sequence[Migration] | None = None,
    *,
    backup: bool = True,
) -> MigrationReport:
    """Bring *conn*'s database up to the latest version.

    *conn* must be in autocommit mode (`isolation_level=None`) with no open
    transaction. *db_path* is the file to back up; omit it for in-memory databases.

    Safe to run from several processes at once: the version check, the adoption
    of legacy versions and the backup happen under one write lock, and each
    migration re-checks the version under its own write lock.
    """
    plan = _validated(migrations if migrations is not None else load_migrations())
    latest = plan[-1].version if plan else 0

    conn.execute("BEGIN IMMEDIATE")
    try:
        # Nothing is written before these checks, so a refused database and the
        # backup are both exactly what was on disk.
        start = current_version(conn)
        if start > latest:
            raise SchemaTooNew(
                f"Database schema is version {start}, newer than this program's "
                f"{latest}. Upgrade legacy-alchemy; the database was not changed."
            )
        pending = [m for m in plan if m.version > start]
        backup_file: Path | None = None
        if pending and backup and db_path is not None and start >= 1:
            # Under our write lock no other migrator runs, so the name is unique,
            # and the copy (read through a second connection) is the committed,
            # pre-migration state.
            backup_file = _backup(db_path, start)
        conn.execute(
            "CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            "version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT "
            "NULL, "
            "checksum TEXT NOT NULL, adopted INTEGER NOT NULL DEFAULT 0)"
        )
        adopted = _adopt_and_verify(conn, plan, start)
        conn.execute("COMMIT")
    except BaseException:
        _rollback(conn)
        raise

    applied: list[int] = []
    for m in pending:
        if _apply(conn, m):
            applied.append(m.version)
    return MigrationReport(
        start, current_version(conn), tuple(applied), adopted, backup_file
    )


def _adopt_and_verify(
    conn: sqlite3.Connection, plan: Sequence[Migration], version: int
) -> tuple[int, ...]:
    """Record legacy versions as adopted and check applied ones are unedited.

    Runs inside the caller's write transaction.
    """
    recorded = {
        row[0]: row[1]
        for row in conn.execute("SELECT version, checksum FROM schema_migrations")
    }
    adopted: list[int] = []
    for m in plan:
        if m.version > version:
            break
        if m.version not in recorded:
            conn.execute(
                "INSERT INTO schema_migrations "
                "(version, name, applied_at, checksum, adopted) VALUES (?, ?, ?, ?, 1)",
                (m.version, m.name, _now(), m.checksum),
            )
            adopted.append(m.version)
        elif recorded[m.version] != m.checksum:
            raise ChecksumMismatch(
                f"Migration {m.version:04d}_{m.name} was applied with different "
                "contents. Applied migrations must not be edited; add a new one."
            )
    return tuple(adopted)


def _apply(conn: sqlite3.Connection, m: Migration) -> bool:
    """Apply one migration in one transaction. False if another process did it."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        # Re-read under the write lock: a concurrent process may have migrated.
        if current_version(conn) >= m.version:
            conn.execute("COMMIT")
            return False
        if current_version(conn) != m.version - 1:
            raise MigrationError(
                f"Cannot apply {m.version:04d}_{m.name}: database is at version "
                f"{current_version(conn)}"
            )
        for statement in split_statements(m.sql):
            conn.execute(statement)
        conn.execute(
            "INSERT OR REPLACE INTO meta (key, value) VALUES ('schema_version', ?)",
            (str(m.version),),
        )
        conn.execute(
            "INSERT INTO schema_migrations (version, name, applied_at, checksum, "
            "adopted) "
            "VALUES (?, ?, ?, ?, 0)",
            (m.version, m.name, _now(), m.checksum),
        )
        conn.execute("COMMIT")
    except BaseException as exc:
        _rollback(conn)
        if isinstance(exc, MigrationError):
            raise
        raise MigrationError(
            f"Migration {m.version:04d}_{m.name} failed and was rolled back: {exc}"
        ) from exc
    return True
