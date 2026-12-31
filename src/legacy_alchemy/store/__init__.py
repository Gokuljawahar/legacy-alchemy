"""SQLite workflow-state store behind repository interfaces.

    with open_store(legacy_dir / "state.db") as store:
        project = store.projects.ensure("demo", str(root))
        ...

Parsed legacy-code facts live in Relate, not here. SQLite keeps projects,
specifications, agent runs, decisions, tasks, costs and other durable work
history. ``open_store`` is the one place that names the workflow-state engine.
"""

from __future__ import annotations

from pathlib import Path

from legacy_alchemy.store.base import Store
from legacy_alchemy.store.migrate import (
    ChecksumMismatch,
    MigrationError,
    MigrationReport,
    SchemaTooNew,
)
from legacy_alchemy.store.models import StoreError, TaskStatus
from legacy_alchemy.store.sqlite import SqliteStore

__all__ = [
    "ChecksumMismatch",
    "MigrationError",
    "MigrationReport",
    "SchemaTooNew",
    "Store",
    "StoreError",
    "TaskStatus",
    "open_store",
]


def open_store(path: Path | str, *, backup: bool = True) -> Store:
    """Open and migrate the state database at *path*."""
    return SqliteStore.open(path, backup=backup)
