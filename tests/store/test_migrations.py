"""Migrations: fresh databases, real legacy databases, failures, concurrency.

The two legacy fixtures in `tests/fixtures/state_db/` were written by the code at
commit e8fc7b4 (before the store existed) and copied with SQLite's backup API:

- `legacy_v2_used.db`: a database written the way `analyze` writes it, version 2,
  with modules, business rules, pipeline state, agent memory and FTS content.
- `legacy_v1_lagging.db`: opened once and closed without `save()`. Its version
  row says 1 although the v2 tables exist, and the v2 indexes are missing. An
  `analyze` that fails before its first stage completes leaves exactly this.

Tests copy a fixture before opening it, because opening changes the file.
"""

from __future__ import annotations

import hashlib
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from legacy_alchemy.store import (
    ChecksumMismatch,
    MigrationError,
    SchemaTooNew,
    open_store,
)
from legacy_alchemy.store.migrate import (
    Migration,
    current_version,
    load_migrations,
    migrate,
    split_statements,
)

FIXTURES = Path(__file__).parents[1] / "fixtures" / "state_db"
LEGACY_TABLES = ("modules", "business_rules", "pipeline", "agent_memory")
V3_TABLES = {
    "projects",
    "source_files",
    "entities",
    "edges",
    "dependencies",
    "mod_tasks",
    "task_deps",
    "agent_runs",
    "decisions",
    "graph_state",
    "graph_pending",
}
LEGACY_INDEXES = {
    "idx_modules_status",
    "idx_modules_language",
    "idx_business_rules_relative_path",
}

#: sha256 of each shipped migration. Editing a shipped migration breaks every
#: database that already applied it (ChecksumMismatch), so this test fails first.
#: Change a migration by adding a new file, never by editing one listed here.
SHIPPED = {
    1: "0001_baseline.sql",
    2: "0002_agent_memory_fts.sql",
    3: "0003_project_graph_tasks.sql",
    4: "0004_legacy_graph.sql",
    5: "0005_parse_cache.sql",
    6: "0006_specs_reviews_costs.sql",
    7: "0007_review_author_on_update.sql",
    8: "0008_agent_started_at.sql",
}
PINNED_CHECKSUMS = {
    1: "0285420794f0ecfbcc5896e9e8000987f732254eb13b6ec035d3f5155e4c02d8",
    2: "6713eb1ccefa04d0d75cc8562d18b0a90ef4ed56e275773e331b0827a21fef91",
    3: "11409b69d9259e945069d0fbe95dd2a2a3157607669bae797d38cf031b11c581",
    4: "2e31e144c89b50f04dc9a7fa805823fe2de135114f4bc5308a077103b9f35be8",
    5: "76953733d758431f2985150609fed7e5553f22dab1190461d3acd13b5e5de107",
    6: "cbb3d29cc1ca738392a1792f26161853e2e948d2a5b0315bf70f7963ea806c1a",
    7: "2ff8c6161322b5bfc42f6b1ef7e1d3fd3aba15f6dc49dcd1c59210d010dd4c2d",
    8: "f6c09f680bd49302cb626a1632e499362df09466696b951b39ecb6a0bc41d7da",
}


def copy_fixture(name: str, tmp_path: Path) -> Path:
    target = tmp_path / ".legacy-alchemy" / "state.db"
    target.parent.mkdir(parents=True)
    shutil.copy(FIXTURES / name, target)
    return target


def connect(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(path, isolation_level=None)


def dump(path: Path, tables: tuple[str, ...] = LEGACY_TABLES) -> dict[str, list[tuple]]:
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return {t: list(c.execute(f'SELECT * FROM "{t}" ORDER BY 1')) for t in tables}
    finally:
        c.close()


def names(path: Path, kind: str) -> set[str]:
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return {
            r[0]
            for r in c.execute(
                "SELECT name FROM sqlite_master WHERE type = ? AND name NOT LIKE "
                "'sqlite_%'",
                (kind,),
            )
        }
    finally:
        c.close()


def recorded(path: Path) -> list[tuple[int, str, int]]:
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return list(
            c.execute("SELECT version, name, adopted FROM schema_migrations ORDER BY 1")
        )
    finally:
        c.close()


# --- the shipped migrations ----------------------------------------------------


def test_migrations_load_in_order_without_gaps() -> None:
    plan = load_migrations()
    assert [(m.version, f"{m.version:04d}_{m.name}.sql") for m in plan] == sorted(
        SHIPPED.items()
    )


def test_checksum_is_the_sha256_of_the_file() -> None:
    root = Path(__file__).parents[2] / "src" / "legacy_alchemy" / "store" / "migrations"
    for m in load_migrations():
        raw = (root / SHIPPED[m.version]).read_text("utf-8").encode("utf-8")
        assert m.checksum == hashlib.sha256(raw).hexdigest()


def test_shipped_migrations_are_not_edited() -> None:
    """If this fails you edited a shipped migration. Revert the edit and add a
    new migration file. Only add an entry here for a new migration."""
    assert {m.version: m.checksum for m in load_migrations()} == PINNED_CHECKSUMS


# --- fresh databases -----------------------------------------------------------


def test_fresh_database_reaches_the_latest_version(tmp_path: Path) -> None:
    db = tmp_path / "state.db"
    with open_store(db) as store:
        report = store.migration_report  # type: ignore[attr-defined]
    assert (report.from_version, report.to_version) == (0, 8)
    assert report.applied == (1, 2, 3, 4, 5, 6, 7, 8) and report.adopted == ()
    assert report.backup is None, "nothing to back up in a new database"
    assert V3_TABLES | set(LEGACY_TABLES) | {"meta", "schema_migrations"} <= names(
        db, "table"
    )
    assert LEGACY_INDEXES <= names(db, "index")
    assert recorded(db) == [
        (1, "baseline", 0),
        (2, "agent_memory_fts", 0),
        (3, "project_graph_tasks", 0),
        (4, "legacy_graph", 0),
        (5, "parse_cache", 0),
        (6, "specs_reviews_costs", 0),
        (7, "review_author_on_update", 0),
        (8, "agent_started_at", 0),
    ]
    assert not list(tmp_path.glob("*.bak*"))


def test_second_open_is_a_no_op(tmp_path: Path) -> None:
    db = tmp_path / "state.db"
    open_store(db).close()
    before = recorded(db)
    with open_store(db) as store:
        report = store.migration_report  # type: ignore[attr-defined]
    assert report.applied == () and report.adopted == () and report.backup is None
    assert recorded(db) == before


def test_in_memory_database_migrates_without_a_backup() -> None:
    with open_store(":memory:") as store:
        assert store.migration_report.to_version == 8  # type: ignore[attr-defined]
        assert store.migration_report.backup is None  # type: ignore[attr-defined]


# --- real legacy databases -----------------------------------------------------


def test_used_v2_database_migrates_and_keeps_every_row(tmp_path: Path) -> None:
    db = copy_fixture("legacy_v2_used.db", tmp_path)
    before = dump(db)
    assert {t: len(rows) for t, rows in before.items()} == {
        "modules": 3,
        "business_rules": 2,
        "pipeline": 4,
        "agent_memory": 2,
    }
    with open_store(db) as store:
        report = store.migration_report  # type: ignore[attr-defined]
    assert (report.from_version, report.to_version) == (2, 8)
    assert report.adopted == (1, 2), "legacy versions are recorded, not re-run"
    assert report.applied == (3, 4, 5, 6, 7, 8)
    assert dump(db) == before
    assert recorded(db) == [
        (1, "baseline", 1),
        (2, "agent_memory_fts", 1),
        (3, "project_graph_tasks", 0),
        (4, "legacy_graph", 0),
        (5, "parse_cache", 0),
        (6, "specs_reviews_costs", 0),
        (7, "review_author_on_update", 0),
        (8, "agent_started_at", 0),
    ]
    c = sqlite3.connect(db)
    hits = [
        r[0]
        for r in c.execute(
            "SELECT relative_path FROM modules_fts WHERE modules_fts MATCH 'payment'"
        )
    ]
    unicode_path = c.execute(
        "SELECT relative_path FROM modules WHERE relative_path LIKE 'caf%'"
    ).fetchone()
    assert c.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert list(c.execute("PRAGMA foreign_key_check")) == []
    c.close()
    assert hits == ["app/service.py"]
    assert unicode_path == ("café/ü.py",)


def test_backup_is_the_untouched_original(tmp_path: Path) -> None:
    db = copy_fixture("legacy_v2_used.db", tmp_path)
    before = dump(db)
    with open_store(db) as store:
        backup = store.migration_report.backup  # type: ignore[attr-defined]
    assert backup == db.with_name("state.db.bak-v2")
    c = sqlite3.connect(f"file:{backup}?mode=ro", uri=True)
    try:
        assert current_version(c) == 2
        tables = {
            r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        assert not (V3_TABLES & tables) and "schema_migrations" not in tables
    finally:
        c.close()
    assert dump(backup) == before


def test_backups_never_overwrite_each_other(tmp_path: Path) -> None:
    db = copy_fixture("legacy_v2_used.db", tmp_path)
    (db.parent / "state.db.bak-v2").write_text("an older backup the user kept")
    with open_store(db) as store:
        backup = store.migration_report.backup  # type: ignore[attr-defined]
    assert backup == db.with_name("state.db.bak-v2.2")
    assert (
        db.parent / "state.db.bak-v2"
    ).read_text() == "an older backup the user kept"


def test_backup_can_be_turned_off(tmp_path: Path) -> None:
    db = copy_fixture("legacy_v2_used.db", tmp_path)
    open_store(db, backup=False).close()
    assert not list(db.parent.glob("*.bak*"))


def test_lagging_v1_database_gets_its_missing_v2_objects(tmp_path: Path) -> None:
    """Version 1 on disk, v2 tables present, v2 indexes missing. 0002 is
    idempotent, so re-running it adds what is missing and fails on nothing."""
    db = copy_fixture("legacy_v1_lagging.db", tmp_path)
    assert names(db, "index") & LEGACY_INDEXES == set()
    before = dump(db)
    with open_store(db) as store:
        report = store.migration_report  # type: ignore[attr-defined]
    assert (report.from_version, report.adopted, report.applied) == (
        1,
        (1,),
        (2, 3, 4, 5, 6, 7, 8),
    )
    assert report.backup == db.with_name("state.db.bak-v1")
    assert LEGACY_INDEXES <= names(db, "index")
    assert dump(db) == before


def test_legacy_api_works_on_a_migrated_database(tmp_path: Path) -> None:
    from legacy_alchemy.store.progress import MigrationState, ModuleStatus

    db = copy_fixture("legacy_v2_used.db", tmp_path)
    open_store(db).close()
    state = MigrationState()
    state.load(db.parent)
    try:
        assert state.progress()["total"] == 3
        assert state.modules["app/models.py"].business_rules == [
            "Users have unique emails",
            "Orders need a user",
        ]
        assert state.memory_get("qa_engineer:payment") == {
            "files": ["app/service.py"],
            "n": 1,
        }
        assert [r["relative_path"] for r in state.search_summaries("payment")] == [
            "app/service.py"
        ]
        state.set_module_status("app/service.py", ModuleStatus.SPEC_READY)
    finally:
        state.close()


def test_opening_through_the_legacy_class_migrates_too(tmp_path: Path) -> None:
    """MigrationState delegates its schema to the store migrator: one authority."""
    from legacy_alchemy.store.progress import MigrationState

    db = copy_fixture("legacy_v2_used.db", tmp_path)
    MigrationState().open(db.parent).close()
    assert [v for v, _, _ in recorded(db)] == [1, 2, 3, 4, 5, 6, 7, 8]
    assert V3_TABLES <= names(db, "table")
    assert db.with_name("state.db.bak-v2").exists()


# --- failures ----------------------------------------------------------------


def _plan_plus(*extra: Migration) -> list[Migration]:
    return [*load_migrations(), *extra]


def test_a_failing_migration_is_rolled_back_completely(tmp_path: Path) -> None:
    db = tmp_path / "state.db"
    open_store(db).close()
    bad = Migration(
        9,
        "broken",
        "CREATE TABLE half_done (x INTEGER);\n"
        "INSERT INTO half_done VALUES (1);\n"
        "THIS IS NOT SQL;\n",
    )
    conn = connect(db)
    try:
        with pytest.raises(
            MigrationError, match="0009_broken failed and was rolled back"
        ):
            migrate(conn, db, _plan_plus(bad))
        assert current_version(conn) == 8
        assert "half_done" not in names(db, "table")
        assert [v for v, _, _ in recorded(db)] == [1, 2, 3, 4, 5, 6, 7, 8]
        assert not conn.in_transaction
    finally:
        conn.close()


def test_an_edited_applied_migration_is_refused(tmp_path: Path) -> None:
    db = tmp_path / "state.db"
    open_store(db).close()
    plan = load_migrations()
    edited = Migration(3, plan[2].name, plan[2].sql + "\n-- edited\n")
    conn = connect(db)
    try:
        with pytest.raises(ChecksumMismatch, match="0003_project_graph_tasks"):
            migrate(conn, db, [plan[0], plan[1], edited, *plan[3:]])
    finally:
        conn.close()


def test_a_database_newer_than_the_code_is_refused_and_left_alone(
    tmp_path: Path,
) -> None:
    db = copy_fixture("legacy_v2_used.db", tmp_path)
    c = connect(db)
    c.execute("UPDATE meta SET value = '99' WHERE key = 'schema_version'")
    c.close()
    before = dump(db)
    tables_before = names(db, "table")
    with pytest.raises(SchemaTooNew, match="version 99"):
        open_store(db)
    assert dump(db) == before
    assert names(db, "table") == tables_before
    assert not list(db.parent.glob("*.bak*"))


@pytest.mark.parametrize("versions", [[1, 3], [2, 3], [1, 1], [0, 1]])
def test_migration_versions_must_be_contiguous(
    tmp_path: Path, versions: list[int]
) -> None:
    plan = [Migration(v, f"m{i}", "SELECT 1;") for i, v in enumerate(versions)]
    conn = connect(tmp_path / "x.db")
    try:
        with pytest.raises(MigrationError, match="without gaps"):
            migrate(conn, None, plan)
    finally:
        conn.close()


# --- the statement splitter -------------------------------------------------------


def test_split_statements_handles_strings_comments_and_triggers() -> None:
    sql = (
        "-- a comment; with a semicolon\n"
        "CREATE TABLE t (a TEXT DEFAULT 'x;y');\n"
        "INSERT INTO t VALUES ('it''s; fine');\n"
        "CREATE TRIGGER tr AFTER INSERT ON t BEGIN\n"
        "  UPDATE t SET a = a || ';';\n"
        "END;\n"
        "-- trailing comment\n"
    )
    stmts = list(split_statements(sql))
    assert len(stmts) == 3
    assert stmts[2].startswith("CREATE TRIGGER") and stmts[2].endswith("END;")


def test_split_statements_rejects_an_unterminated_statement() -> None:
    with pytest.raises(MigrationError, match="Incomplete"):
        list(split_statements("CREATE TABLE t (a TEXT);\nINSERT INTO t VALUES (1)\n"))


# --- concurrency ---------------------------------------------------------------


def test_a_migration_applied_meanwhile_by_another_process_is_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Forces the interleaving the subprocess test below only hits by chance:
    connection A has decided what to apply; before its first step, connection B
    migrates the whole database. A must notice under its write lock and skip."""
    import legacy_alchemy.store.migrate as mig

    db = tmp_path / "state.db"
    real_apply = mig._apply
    other_ran = False

    def apply_after_other_process(conn: sqlite3.Connection, m: Migration) -> bool:
        nonlocal other_ran
        if not other_ran:
            other_ran = True
            other = connect(db)
            try:
                assert mig.migrate(other, db).applied == (1, 2, 3, 4, 5, 6, 7, 8)
            finally:
                other.close()
        return real_apply(conn, m)

    monkeypatch.setattr(mig, "_apply", apply_after_other_process)
    conn = connect(db)
    try:
        report = mig.migrate(conn, db)
    finally:
        conn.close()
    assert other_ran
    assert (report.from_version, report.to_version, report.applied) == (0, 8, ())
    assert [v for v, _, _ in recorded(db)] == [1, 2, 3, 4, 5, 6, 7, 8]


def _rollback_journal_db(tmp_path: Path) -> Path:
    db = tmp_path / "rollback.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE t (a)")
    c.commit()
    c.close()
    return db


def test_wal_switch_fails_at_once_while_another_connection_writes(
    tmp_path: Path,
) -> None:
    """The SQLite behaviour enable_wal exists for: with a write lock held
    elsewhere, the switch does not wait for the busy timeout."""
    db = _rollback_journal_db(tmp_path)
    writer = connect(db)
    writer.execute("BEGIN IMMEDIATE")
    other = connect(db)
    other.execute("PRAGMA busy_timeout = 2000")
    try:
        started = time.monotonic()
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            other.execute("PRAGMA journal_mode = WAL")
        assert time.monotonic() - started < 1.0, "expected to fail without waiting"
    finally:
        writer.execute("ROLLBACK")
        writer.close()
        other.close()


def test_enable_wal_waits_for_a_writer_to_finish(tmp_path: Path) -> None:
    """Deterministic version of the race the six-process test hits by chance."""
    from legacy_alchemy.store.sqlite import enable_wal

    db = _rollback_journal_db(tmp_path)
    writer = sqlite3.connect(db, isolation_level=None, check_same_thread=False)
    writer.execute("BEGIN IMMEDIATE")
    release = threading.Timer(0.3, lambda: writer.execute("COMMIT"))
    other = connect(db)
    try:
        release.start()
        started = time.monotonic()
        enable_wal(other, timeout_s=5)
        waited = time.monotonic() - started
        assert other.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert waited >= 0.25, (
            f"switched after {waited:.3f}s while the writer held its lock"
        )
    finally:
        release.join()
        writer.close()
        other.close()


def test_enable_wal_gives_up_after_its_timeout(tmp_path: Path) -> None:
    from legacy_alchemy.store.sqlite import enable_wal

    db = _rollback_journal_db(tmp_path)
    writer = connect(db)
    writer.execute("BEGIN IMMEDIATE")
    other = connect(db)
    try:
        started = time.monotonic()
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            enable_wal(other, timeout_s=0.3)
        assert 0.25 <= time.monotonic() - started < 2.0
    finally:
        writer.execute("ROLLBACK")
        writer.close()
        other.close()


_OPEN = (
    "import sys\n"
    "from legacy_alchemy.store import open_store\n"
    "with open_store(sys.argv[1]) as s:\n"
    "    r = s.migration_report\n"
    "    print(r.from_version, r.to_version, len(r.applied), len(r.adopted))\n"
)


@pytest.mark.slow  # six processes, timing-dependent; the tests above are deterministic
@pytest.mark.parametrize("fixture", [None, "legacy_v2_used.db"])
def test_concurrent_first_opens_migrate_exactly_once(
    tmp_path: Path, fixture: str | None
) -> None:
    db = copy_fixture(fixture, tmp_path) if fixture else tmp_path / "state.db"
    before = dump(db) if fixture else None
    procs = [
        subprocess.Popen(
            [sys.executable, "-c", _OPEN, str(db)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for _ in range(6)
    ]
    results = [p.communicate(timeout=60) for p in procs]
    assert all(p.returncode == 0 for p in procs), [err for _, err in results]
    applied = sum(int(out.split()[2]) for out, _ in results)
    adopted = sum(int(out.split()[3]) for out, _ in results)
    if fixture:
        assert (applied, adopted) == (6, 2)
        assert dump(db) == before
        backups = sorted(p.name for p in db.parent.glob("*.bak*"))
        assert backups and backups[0] == "state.db.bak-v2"
    else:
        assert (applied, adopted) == (8, 0)
    assert [v for v, _, _ in recorded(db)] == [1, 2, 3, 4, 5, 6, 7, 8]
    c = sqlite3.connect(db)
    assert c.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    c.close()
