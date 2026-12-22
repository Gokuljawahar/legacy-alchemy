"""The SQLite connection for the workflow's LangGraph checkpoints (task 17).

The workflow keeps its checkpoints in their own file, `workflow.db`, beside
`state.db`. Only `store/` opens SQL connections (R3.4), so the workflow gets
its connection here, and the error class its retry policy waits on.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from legacy_alchemy.store.sqlite import BUSY_TIMEOUT_MS

#: A store error worth retrying: the database was busy or locked.
TransientStoreError = sqlite3.OperationalError


def checkpoint_connection(path: Path) -> sqlite3.Connection:
    """A connection LangGraph's SqliteSaver may use from several threads."""
    conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    return conn
