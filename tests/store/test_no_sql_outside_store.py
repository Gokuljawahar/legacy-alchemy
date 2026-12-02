"""R3.4: application code outside the repository layer issues no SQL.

Only `legacy_alchemy/store/` may import an SQL driver or library. `state.py` is
the legacy state class; T14 turns it into a shim over the store and removes it
from the allowlist. `agents/orchestrator.py` reaches into it with
`_ensure_db()` and raw SQL for `analyze --force`; T14 removes that too.

The allowlists may only shrink. A new entry needs a reason in this file.
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).parents[2] / "src" / "legacy_alchemy"
SQL_MODULES = {
    "sqlite3",
    "sqlite_utils",
    "sqlalchemy",
    "psycopg",
    "psycopg2",
    "pymysql",
}

#: modules (relative to src/legacy_alchemy) allowed to import an SQL library
SQL_IMPORT_ALLOWED = {"state.py"}
#: modules allowed to reach into the legacy state's raw connection
RAW_DB_ACCESS_ALLOWED = {"state.py", "agents/orchestrator.py"}


def _modules() -> list[tuple[str, ast.Module]]:
    out = []
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC).as_posix()
        if rel.startswith("store/"):
            continue
        out.append((rel, ast.parse(path.read_text())))
    return out


def test_no_sql_library_is_imported_outside_the_store() -> None:
    offenders: dict[str, list[str]] = {}
    for rel, tree in _modules():
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                names = [node.module.split(".")[0]]
            hits = sorted(SQL_MODULES & set(names))
            if hits and rel not in SQL_IMPORT_ALLOWED:
                offenders.setdefault(rel, []).extend(hits)
    assert offenders == {}


def test_nothing_new_reaches_into_the_legacy_connection() -> None:
    offenders = []
    for rel, tree in _modules():
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr == "_ensure_db":
                if rel not in RAW_DB_ACCESS_ALLOWED:
                    offenders.append(rel)
    assert offenders == []


def test_the_allowlists_are_still_needed() -> None:
    """When T14 removes the last use, this fails until the entry is deleted."""
    used_sql = {
        rel
        for rel, tree in _modules()
        for node in ast.walk(tree)
        if (
            isinstance(node, ast.Import)
            and any(a.name.split(".")[0] in SQL_MODULES for a in node.names)
        )
        or (
            isinstance(node, ast.ImportFrom)
            and (node.module or "").split(".")[0] in SQL_MODULES
        )
    }
    used_raw = {
        rel
        for rel, tree in _modules()
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute) and node.attr == "_ensure_db"
    }
    assert SQL_IMPORT_ALLOWED <= used_sql, SQL_IMPORT_ALLOWED - used_sql
    assert RAW_DB_ACCESS_ALLOWED <= used_raw, RAW_DB_ACCESS_ALLOWED - used_raw
