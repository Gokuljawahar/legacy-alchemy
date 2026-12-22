"""Legacy `MigrationState` writes are durable without `save()`.

Found while building T6: with sqlite-utils 4, some calls leave an implicit
transaction open, and `close()` rolled it back. Measured on the code before
T6, on a fresh database every write below was lost; on a database `analyze`
had already migrated, business rules written by `set_module_status` right after
`register_modules` were lost. `analyze` was not affected, because it calls
`save()` after every stage. `close()` now commits.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path

import pytest

from legacy_alchemy.store.progress import MigrationState, ModuleStatus


def counts(d: Path) -> dict[str, int | str]:
    c = sqlite3.connect(d / "state.db")
    try:
        out: dict[str, int | str] = {
            t: c.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
            for t in ("modules", "business_rules", "agent_memory")
        }
        out["version"] = c.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()[0]
        return out
    finally:
        c.close()


def register(s: MigrationState) -> None:
    s.register_modules(["a.py"], {"a.py": "python"})


def register_and_rule(s: MigrationState) -> None:
    register(s)
    s.set_module_status(
        "a.py", ModuleStatus.SPEC_READY, summary="x", business_rules=["r1"]
    )


def remember(s: MigrationState) -> None:
    s.memory_set("k", {"v": 1}, agent="qa")


def remember_then_register(s: MigrationState) -> None:
    remember(s)
    register(s)


CASES: list[tuple[str, Callable[[MigrationState], None], dict[str, int]]] = [
    (
        "register_modules",
        register,
        {"modules": 1, "business_rules": 0, "agent_memory": 0},
    ),
    (
        "register + status with rules",
        register_and_rule,
        {"modules": 1, "business_rules": 1, "agent_memory": 0},
    ),
    ("memory_set", remember, {"modules": 0, "business_rules": 0, "agent_memory": 1}),
    (
        "memory_set then register",
        remember_then_register,
        {"modules": 1, "business_rules": 0, "agent_memory": 1},
    ),
]


@pytest.mark.parametrize("already_migrated", [False, True])
@pytest.mark.parametrize(
    ("label", "writes", "expected"), CASES, ids=[c[0] for c in CASES]
)
def test_writes_survive_close_without_save(
    tmp_path: Path,
    already_migrated: bool,
    label: str,
    writes: Callable[[MigrationState], None],
    expected: dict[str, int],
) -> None:
    if already_migrated:
        MigrationState().open(tmp_path).close()
    s = MigrationState()
    s.open(tmp_path)
    writes(s)
    s.close()
    assert counts(tmp_path) == {**expected, "version": "5"}, label


def test_the_legacy_class_is_not_transactional(tmp_path: Path) -> None:
    """Writes made before an exception are kept. sqlite-utils commits some calls
    itself, so rolling back would only undo part of them. One rule instead:
    every write is durable. Use `legacy_alchemy.store` for atomic sessions."""
    MigrationState().open(tmp_path).close()
    with pytest.raises(RuntimeError), MigrationState().open(tmp_path) as s:
        register_and_rule(s)
        raise RuntimeError("stop")
    assert counts(tmp_path)["modules"] == 1
    assert counts(tmp_path)["business_rules"] == 1


def test_a_with_block_that_ends_normally_commits(tmp_path: Path) -> None:
    with MigrationState().open(tmp_path) as s:
        register_and_rule(s)
    assert counts(tmp_path)["business_rules"] == 1


def test_the_schema_version_is_committed_on_first_open(tmp_path: Path) -> None:
    """Before T6, opening and closing a new database left version 1."""
    MigrationState().open(tmp_path).close()
    assert counts(tmp_path)["version"] == "5"
