"""Migrations 0006 through 0009 preserve workflow history.

A database at version 5 keeps projects, runs, tasks and legacy workflow records.
Migration 0009 deliberately retires its SQLite code graph because Relate is now
canonical. The specs tables still enforce independent review, retained attempts
and unknown usage as NULL.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from legacy_alchemy.store import open_store
from legacy_alchemy.store.migrate import current_version, load_migrations, migrate

H1, H2 = "1" * 64, "2" * 64
OLD_TABLES = (
    "projects",
    "source_files",
    "entities",
    "edges",
    "dependencies",
    "agent_runs",
    "mod_tasks",
    "data_stores",
    "graph_state",
    "modules",
    "business_rules",
    "agent_memory",
    "meta",
)
GRAPH_TABLES = {
    "source_files",
    "entities",
    "edges",
    "dependencies",
    "data_stores",
    "graph_state",
}


def connect(db: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db, isolation_level=None)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def v5_with_data(db: Path) -> None:
    conn = sqlite3.connect(db, isolation_level=None)
    migrate(conn, db, load_migrations()[:5], backup=False)
    assert current_version(conn) == 5
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(
        f"""
        INSERT INTO projects VALUES (1, 'demo', '/p', 'src', '2026-01-01');
        INSERT INTO source_files (id, project_id, path, language, sha256, lines,
            parse_status, facts_json, parsed_at)
        VALUES (1, 1, 'A.cbl', 'cobol', '{H1}', 500, 'parsed', '{{}}', '2026-01-01'),
               (2, 1, 'B.cpy', 'copybook', '{H2}', 40, 'unparsed', NULL, '2026-01-01');
        INSERT INTO entities (id, project_id, file_id, node_id, kind, name,
            qualified_name, start_line, end_line)
        VALUES (1, 1, 1, 'A.cbl', 'module', 'A', 'A.cbl', 1, 500),
               (2, 1, 1, 'A.cbl::A.MAIN', 'paragraph', 'MAIN', 'A.MAIN', 10, 20);
        INSERT INTO data_stores VALUES (1, 1, 'table', 'ACCT', '');
        INSERT INTO edges (id, project_id, kind, src_entity_id, dst_entity_id,
            dst_ref, line, resolution, reason, candidates_json)
        VALUES (1, 1, 'DEFINES', 1, 2, 'A.MAIN', 10, 'exact', 'containment', '[]');
        INSERT INTO agent_runs (id, project_id, agent, contract, input_json,
            status, started_at)
        VALUES (1, 1, 'analyst', 'analyst-input@1', '{{}}', 'succeeded', 'now'),
               (2, 1, 'reviewer', 'reviewer-input@1', '{{}}', 'succeeded', 'now');
        INSERT INTO agent_memory (key, value, agent, updated_at)
        VALUES ('k', '"v"', 'qa', '2026-01-01');
        INSERT INTO modules (relative_path, language, status, updated_at)
        VALUES ('A.cbl', 'cobol', 'analyzed', '2026-01-01');
        INSERT INTO business_rules (relative_path, rule, created_at)
        VALUES ('A.cbl', 'rate defaults', '2026-01-01');
        INSERT INTO graph_state (project_id, generation) VALUES (1, 3);
        INSERT INTO mod_tasks (id, project_id, title, kind, created_at, updated_at)
        VALUES (1, 1, 'port A', 'module', '2026-01-01', '2026-01-01');
        INSERT INTO dependencies (id, project_id, source_file_id, target, kind,
            target_file_id, line, resolution)
        VALUES (1, 1, 1, 'B.cpy', 'internal', 2, 5, 'exact');
        """
    )
    conn.close()


def dump(db: Path) -> dict[str, list[tuple[object, ...]]]:
    conn = sqlite3.connect(db)
    try:
        existing = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        return {
            table: conn.execute(f'SELECT * FROM "{table}" ORDER BY 1').fetchall()
            for table in OLD_TABLES
            if table != "meta" and table in existing
        }
    finally:
        conn.close()


@pytest.fixture
def db(tmp_path: Path) -> Path:
    path = tmp_path / "state.db"
    v5_with_data(path)
    return path


def test_a_v5_database_upgrades_without_losing_data(db: Path) -> None:
    before = dump(db)
    assert all(before.values()), [t for t, rows in before.items() if not rows]
    with open_store(db) as store:
        report = store.migration_report  # type: ignore[attr-defined]
    assert (report.from_version, report.to_version, report.applied) == (
        5,
        9,
        (6, 7, 8, 9),
    )
    assert report.backup == db.with_name("state.db.bak-v5")
    assert dump(report.backup) == before
    after = dump(db)
    # 0008 adds agent_started_at (unknown/NULL for old runs); 0009 adds the
    # unknown Relate graph generation as 0. Every earlier value is unchanged.
    assert [row[-2] for row in after["agent_runs"]] == [None] * len(
        before["agent_runs"]
    )
    assert [row[-1] for row in after["agent_runs"]] == [0] * len(before["agent_runs"])
    after["agent_runs"] = [row[:-2] for row in after["agent_runs"]]
    assert GRAPH_TABLES.isdisjoint(after)
    assert after == {
        table: rows for table, rows in before.items() if table not in GRAPH_TABLES
    }
    conn = connect(db)
    try:
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        for table in ("specs", "spec_rules", "rule_citations", "reviews", "run_costs"):
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone() == (0,)
    finally:
        conn.close()


@pytest.fixture
def v6(db: Path) -> sqlite3.Connection:
    open_store(db).close()
    conn = connect(db)
    yield conn  # type: ignore[misc]
    conn.close()


def add_spec(conn: sqlite3.Connection, spec_id: int, run_id: int, attempt: int) -> None:
    conn.execute(
        "INSERT INTO specs (id, project_id, module_path, source_sha256, attempt, "
        "status, run_id, contract, body_json, created_at) "
        "VALUES (?, 1, 'A.cbl', ?, ?, 'draft', ?, 'analyst-output@1', '{}', 'now')",
        (spec_id, H1, attempt, run_id),
    )
    conn.execute(
        "INSERT INTO spec_rules (id, spec_id, rule_key, position, title, statement, "
        "confidence) VALUES (?, ?, 'BR-A-001', 1, 't', 's', 'high')",
        (spec_id, spec_id),
    )
    # a copybook of the context, with its own hash
    conn.execute(
        "INSERT INTO rule_citations (rule_id, path, start_line, end_line, "
        "file_sha256) VALUES (?, 'B.cpy', 5, 9, ?)",
        (spec_id, H2),
    )


def review(conn: sqlite3.Connection, spec_id: int, run_id: int, verdict: str) -> None:
    findings = (
        '[{"rule_id": "BR-A-001", "problem": "p"}]' if verdict == "reject" else "[]"
    )
    conn.execute(
        "INSERT INTO reviews (spec_id, run_id, verdict, contract, findings_json, "
        "created_at) VALUES (?, ?, ?, 'reviewer-output@1', ?, 'now')",
        (spec_id, run_id, verdict, findings),
    )


def test_a_run_may_not_review_the_spec_it_wrote(v6: sqlite3.Connection) -> None:
    add_spec(v6, 1, run_id=1, attempt=1)
    with pytest.raises(
        sqlite3.IntegrityError, match="may not review the spec it wrote"
    ):
        review(v6, 1, run_id=1, verdict="accept")
    review(v6, 1, run_id=2, verdict="accept")


def test_a_rejection_needs_findings(v6: sqlite3.Connection) -> None:
    add_spec(v6, 1, run_id=1, attempt=1)
    with pytest.raises(sqlite3.IntegrityError):
        v6.execute(
            "INSERT INTO reviews (spec_id, run_id, verdict, contract, created_at) "
            "VALUES (1, 2, 'reject', 'reviewer-output@1', 'now')"
        )


def test_a_retry_keeps_the_rejected_spec_and_its_review(v6: sqlite3.Connection) -> None:
    v6.execute(
        "INSERT INTO agent_runs (id, project_id, agent, contract, input_json, status, "
        "started_at) VALUES (3, 1, 'analyst', 'analyst-input@1', '{}', 'succeeded', "
        "'now')"
    )
    add_spec(v6, 1, run_id=1, attempt=1)
    review(v6, 1, run_id=2, verdict="reject")
    v6.execute("UPDATE specs SET status = 'rejected' WHERE id = 1")
    add_spec(v6, 2, run_id=3, attempt=2)
    assert v6.execute(
        "SELECT attempt, status FROM specs ORDER BY attempt"
    ).fetchall() == [(1, "rejected"), (2, "draft")]
    assert v6.execute("SELECT spec_id, verdict FROM reviews").fetchall() == [
        (1, "reject")
    ]
    assert v6.execute(
        "SELECT path, file_sha256 FROM rule_citations ORDER BY id"
    ).fetchall() == [("B.cpy", H2), ("B.cpy", H2)]
    # the same attempt cannot be written twice
    with pytest.raises(sqlite3.IntegrityError):
        add_spec(v6, 3, run_id=2, attempt=2)


def test_unreported_usage_is_null_and_negative_usage_is_refused(
    v6: sqlite3.Connection,
) -> None:
    v6.execute(
        "INSERT INTO run_costs (project_id, run_id, stage, agent, recorded_at) "
        "VALUES (1, 1, 'spec', 'analyst', 'now')"
    )
    assert v6.execute(
        "SELECT input_tokens, output_tokens, cost_usd FROM run_costs"
    ).fetchall() == [(None, None, None)]
    with pytest.raises(sqlite3.IntegrityError):
        v6.execute(
            "INSERT INTO run_costs (project_id, stage, agent, cost_usd, recorded_at) "
            "VALUES (1, 'spec', 'analyst', -1, 'now')"
        )


def test_a_citation_line_range_must_be_ordered(v6: sqlite3.Connection) -> None:
    add_spec(v6, 1, run_id=1, attempt=1)
    with pytest.raises(sqlite3.IntegrityError):
        v6.execute(
            "INSERT INTO rule_citations (rule_id, path, start_line, end_line, "
            "file_sha256) VALUES (1, 'A.cbl', 9, 3, ?)",
            (H1,),
        )
