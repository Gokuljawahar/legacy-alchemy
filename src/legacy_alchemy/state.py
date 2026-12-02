"""Persistent migration state — SQLite backend via sqlite-utils.

Schema (DB file: .legacy-alchemy/state.db)
-------------------------------------------

  meta              — schema version + pipeline-level key/value pairs
  modules           — one row per source file; tracks lifecycle status
  business_rules    — one row per rule; FK → modules.relative_path
  agent_memory      — key/value store for cross-session agent facts
  modules_fts       — FTS5 virtual table mirroring modules(summary)

Schema version is stored in meta('schema_version').  _migrate() applies
any missing upgrades automatically on every open() so callers never
need to think about schema management.

Public API is intentionally identical to the old JSON backend so all
agents, the orchestrator, the CLI, and the MCP server work without
changes.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from typing import Any, cast

import sqlite_utils

DB_FILE = "state.db"
SCHEMA_VERSION = 2  # bump when adding a new migration step
PARSE_PARTIAL_PREFIX = "parse_partial:"  # agent_memory key prefix, see partial_files()


# ---------------------------------------------------------------------------
# Enums  (unchanged)
# ---------------------------------------------------------------------------


class ModuleStatus(str, Enum):  # noqa: UP042  # StrEnum would change str()/format()
    PENDING = "pending"
    ANALYZING = "analyzing"
    ANALYZED = "analyzed"
    SPEC_READY = "spec_ready"
    ERROR = "error"


class PipelineStatus(str, Enum):  # noqa: UP042  # StrEnum would change str()/format()
    IDLE = "idle"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


# ---------------------------------------------------------------------------
# In-memory value objects (same shape as before so agents don't change)
# ---------------------------------------------------------------------------


@dataclass
class ModuleState:
    relative_path: str
    status: ModuleStatus = ModuleStatus.PENDING
    language: str = ""
    summary: str = ""
    business_rules: list[str] = field(default_factory=list)
    spec_path: str = ""
    error: str = ""
    updated_at: str = ""


# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _tbl(db: sqlite_utils.Database, name: str) -> sqlite_utils.db.Table:
    """Typed accessor: every table used here is a real table, never a view."""
    return cast(sqlite_utils.db.Table, db[name])


def _open_db(legacy_dir: Path) -> sqlite_utils.Database:
    db = sqlite_utils.Database(legacy_dir / DB_FILE)
    # WAL mode: allows concurrent readers alongside a writer
    db.conn.execute("PRAGMA journal_mode=WAL")
    db.conn.execute("PRAGMA busy_timeout=5000")
    _migrate(db)
    return db


def _migrate(db: sqlite_utils.Database) -> None:
    """Apply schema migrations in order.  Idempotent — safe to call every open."""

    # ── v1: baseline schema ──────────────────────────────────────────────────
    if "meta" not in db.table_names():
        _tbl(db, "meta").insert({"key": "schema_version", "value": "0"}, pk="key")

    current = int(_tbl(db, "meta").get("schema_version")["value"])

    if current < 1:
        _tbl(db, "modules").create(
            {
                "relative_path": str,
                "status": str,
                "language": str,
                "summary": str,
                "spec_path": str,
                "error": str,
                "updated_at": str,
            },
            pk="relative_path",
            if_not_exists=True,
        )
        _tbl(db, "business_rules").create(
            {
                "id": int,
                "relative_path": str,
                "rule": str,
                "created_at": str,
            },
            pk="id",
            foreign_keys=[("relative_path", "modules", "relative_path")],
            if_not_exists=True,
        )
        _tbl(db, "pipeline").create(
            {
                "key": str,
                "value": str,
            },
            pk="key",
            if_not_exists=True,
        )
        for k, v in [
            ("pipeline_status", PipelineStatus.IDLE.value),
            ("source_root", ""),
            ("started_at", ""),
            ("completed_at", ""),
        ]:
            _tbl(db, "pipeline").insert({"key": k, "value": v}, pk="key", ignore=True)

        _tbl(db, "meta").upsert({"key": "schema_version", "value": "1"}, pk="key")

    # ── v2: agent_memory + FTS5 on summaries ─────────────────────────────────
    if current < 2:
        _tbl(db, "agent_memory").create(
            {
                "key": str,
                "value": str,
                "agent": str,
                "updated_at": str,
            },
            pk="key",
            if_not_exists=True,
        )
        # FTS5 virtual table for fast full-text search over summaries
        if "modules_fts" not in db.table_names():
            db.conn.execute("""
                CREATE VIRTUAL TABLE modules_fts
                USING fts5(relative_path, summary, content=modules, content_rowid=rowid)
            """)
            # populate from existing rows
            db.conn.execute("INSERT INTO modules_fts(modules_fts) VALUES('rebuild')")
        # Index for common agent queries
        _tbl(db, "modules").create_index(["status"], if_not_exists=True)
        _tbl(db, "modules").create_index(["language"], if_not_exists=True)
        _tbl(db, "business_rules").create_index(["relative_path"], if_not_exists=True)

        _tbl(db, "meta").upsert({"key": "schema_version", "value": "2"}, pk="key")


def _sync_fts(db: sqlite_utils.Database) -> None:
    """Rebuild FTS index after any module upsert."""
    try:
        db.conn.execute("INSERT INTO modules_fts(modules_fts) VALUES('rebuild')")
    except Exception:
        pass  # FTS may not exist on very old DBs opened before v2


# ---------------------------------------------------------------------------
# MigrationState — same public interface as the old JSON backend
# ---------------------------------------------------------------------------


class MigrationState:
    """Wraps a sqlite-utils Database and exposes the same API as before.

    One instance per pipeline run.  Call open(legacy_dir) or load(legacy_dir)
    before any other method.
    """

    def __init__(self) -> None:
        self._db: sqlite_utils.Database | None = None
        self._legacy_dir: Path | None = None

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def _ensure_db(self) -> sqlite_utils.Database:
        if self._db is None:
            raise RuntimeError("Call load() or open() before using MigrationState")
        return self._db

    def open(self, legacy_dir: Path) -> MigrationState:
        """Open (or create) the state DB.  Runs migrations automatically."""
        self._legacy_dir = legacy_dir
        self._db = _open_db(legacy_dir)
        return self

    def close(self) -> None:
        """Explicitly close the DB connection."""
        if self._db is not None:
            try:
                self._db.conn.close()
            except Exception:
                pass
            self._db = None

    def __del__(self) -> None:
        self.close()

    def __enter__(self) -> MigrationState:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    # ------------------------------------------------------------------
    # Pipeline-level metadata  (stored in the `pipeline` table)
    # ------------------------------------------------------------------

    def _get_pipeline(self) -> dict[str, str]:
        db = self._ensure_db()
        return {row["key"]: row["value"] for row in _tbl(db, "pipeline").rows}

    def _set_pipeline(self, **kwargs: str) -> None:
        db = self._ensure_db()
        for k, v in kwargs.items():
            _tbl(db, "pipeline").upsert({"key": k, "value": v}, pk="key")

    @property
    def pipeline_status(self) -> PipelineStatus:
        return PipelineStatus(self._get_pipeline().get("pipeline_status", "idle"))

    @pipeline_status.setter
    def pipeline_status(self, v: PipelineStatus) -> None:
        self._set_pipeline(pipeline_status=v.value)

    @property
    def source_root(self) -> str:
        return self._get_pipeline().get("source_root", "")

    @property
    def started_at(self) -> str:
        return self._get_pipeline().get("started_at", "")

    @property
    def completed_at(self) -> str:
        return self._get_pipeline().get("completed_at", "")

    # ------------------------------------------------------------------
    # modules dict — lazy-loaded property for compatibility with code
    # that iterates state.modules directly (mcp_server, cli)
    # ------------------------------------------------------------------

    @property
    def modules(self) -> dict[str, ModuleState]:
        return {m.relative_path: m for m in self._iter_modules()}

    def _iter_modules(self) -> list[ModuleState]:
        db = self._ensure_db()
        rows = list(_tbl(db, "modules").rows)
        if not rows:
            return []
        # Bulk-fetch all business rules in one query
        rules_map: dict[str, list[str]] = {}
        for row in _tbl(db, "business_rules").rows:
            rules_map.setdefault(row["relative_path"], []).append(row["rule"])

        result = []
        for row in rows:
            result.append(
                ModuleState(
                    relative_path=row["relative_path"],
                    status=ModuleStatus(row["status"]),
                    language=row.get("language", ""),
                    summary=row.get("summary", ""),
                    business_rules=rules_map.get(row["relative_path"], []),
                    spec_path=row.get("spec_path", ""),
                    error=row.get("error", ""),
                    updated_at=row.get("updated_at", ""),
                )
            )
        return result

    # ------------------------------------------------------------------
    # Mutation helpers
    # ------------------------------------------------------------------

    def register_modules(
        self, relative_paths: list[str], language_map: dict[str, str]
    ) -> None:
        """Insert any files not already tracked (preserves existing status)."""
        db = self._ensure_db()
        existing = {row["relative_path"] for row in _tbl(db, "modules").rows}
        new_rows = [
            {
                "relative_path": rel,
                "status": ModuleStatus.PENDING.value,
                "language": language_map.get(rel, ""),
                "summary": "",
                "spec_path": "",
                "error": "",
                "updated_at": _now(),
            }
            for rel in relative_paths
            if rel not in existing
        ]
        if new_rows:
            _tbl(db, "modules").insert_all(new_rows, pk="relative_path", ignore=True)
            _sync_fts(db)

    def set_module_status(
        self,
        relative_path: str,
        status: ModuleStatus,
        *,
        summary: str = "",
        business_rules: list[str] | None = None,
        spec_path: str = "",
        error: str = "",
    ) -> None:
        db = self._ensure_db()
        update: dict[str, Any] = {
            "relative_path": relative_path,
            "status": status.value,
            "updated_at": _now(),
        }
        if summary:
            update["summary"] = summary
        if spec_path:
            update["spec_path"] = spec_path
        if error:
            update["error"] = error

        _tbl(db, "modules").upsert(update, pk="relative_path")

        # Replace business rules atomically
        if business_rules is not None:
            _tbl(db, "business_rules").delete_where(
                "relative_path = ?", [relative_path]
            )
            if business_rules:
                _tbl(db, "business_rules").insert_all(
                    [
                        {
                            "relative_path": relative_path,
                            "rule": r,
                            "created_at": _now(),
                        }
                        for r in business_rules
                    ]
                )

        _sync_fts(db)

    def mark_pipeline_running(self, source_root: str) -> None:
        self._set_pipeline(
            pipeline_status=PipelineStatus.RUNNING.value,
            source_root=source_root,
            started_at=_now(),
        )

    def mark_pipeline_complete(self) -> None:
        self._set_pipeline(
            pipeline_status=PipelineStatus.COMPLETED.value,
            completed_at=_now(),
        )

    def mark_pipeline_failed(self) -> None:
        self._set_pipeline(
            pipeline_status=PipelineStatus.FAILED.value,
            completed_at=_now(),
        )

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------

    def modules_by_status(self, status: ModuleStatus) -> list[ModuleState]:
        db = self._ensure_db()
        rows = list(_tbl(db, "modules").rows_where("status = ?", [status.value]))
        if not rows:
            return []
        paths = [r["relative_path"] for r in rows]
        rules_map: dict[str, list[str]] = {}
        for row in _tbl(db, "business_rules").rows_where(
            f"relative_path IN ({','.join('?' * len(paths))})", paths
        ):
            rules_map.setdefault(row["relative_path"], []).append(row["rule"])
        return [
            ModuleState(
                relative_path=r["relative_path"],
                status=ModuleStatus(r["status"]),
                language=r.get("language", ""),
                summary=r.get("summary", ""),
                business_rules=rules_map.get(r["relative_path"], []),
                spec_path=r.get("spec_path", ""),
                error=r.get("error", ""),
                updated_at=r.get("updated_at", ""),
            )
            for r in rows
        ]

    def progress(self) -> dict[str, int]:
        db = self._ensure_db()
        counts: dict[str, int] = {s.value: 0 for s in ModuleStatus}
        for row in db.execute(
            "SELECT status, COUNT(*) as n FROM modules GROUP BY status"
        ).fetchall():
            counts[row[0]] = row[1]
        counts["total"] = sum(counts[v] for v in [s.value for s in ModuleStatus])
        return counts

    def search_summaries(self, query: str, limit: int = 20) -> list[dict[str, str]]:
        """Full-text search over module summaries using FTS5.

        Returns list of {relative_path, snippet} dicts.
        """
        db = self._ensure_db()
        try:
            rows = db.execute(
                """
                SELECT m.relative_path,
                       snippet(modules_fts, 1, '[', ']', '…', 10) as snippet
                FROM modules_fts f
                JOIN modules m ON m.relative_path = f.relative_path
                WHERE modules_fts MATCH ?
                ORDER BY rank
                LIMIT ?
                """,
                [query, limit],
            ).fetchall()
            return [{"relative_path": r[0], "snippet": r[1]} for r in rows]
        except Exception:
            return []

    def memory_set(self, key: str, value: Any, agent: str = "") -> None:
        """Store a cross-session agent memory entry."""
        db = self._ensure_db()
        _tbl(db, "agent_memory").upsert(
            {
                "key": key,
                "value": json.dumps(value),
                "agent": agent,
                "updated_at": _now(),
            },
            pk="key",
        )

    def memory_get(self, key: str, default: Any = None) -> Any:
        """Retrieve a cross-session agent memory entry."""
        db = self._ensure_db()
        try:
            row = _tbl(db, "agent_memory").get(key)
            return json.loads(row["value"])
        except Exception:
            return default

    def memory_all(self, agent: str = "") -> dict[str, Any]:
        """Return all memory entries, optionally filtered by agent."""
        db = self._ensure_db()
        where = "agent = ?" if agent else None
        params = [agent] if agent else []
        return {
            row["key"]: json.loads(row["value"])
            for row in _tbl(db, "agent_memory").rows_where(where, params)
        }

    def partial_files(self) -> dict[str, str]:
        """Files the parser could not read: relative path -> "SyntaxError at line 3".

        Interim storage in `agent_memory` until T8 keeps `parse_status` with the
        file. `ask` uses it so a broken file does not look empty.
        """
        return {
            key[len(PARSE_PARTIAL_PREFIX) :]: str(value)
            for key, value in sorted(self.memory_all(agent="scanner").items())
            if key.startswith(PARSE_PARTIAL_PREFIX)
        }

    # ------------------------------------------------------------------
    # Persistence compatibility  (save/load keep the old call sites working)
    # ------------------------------------------------------------------

    def save(self, legacy_dir: Path) -> None:
        """Commit any pending WAL frames.  Kept for API compatibility."""
        if self._db is not None:
            try:
                self._db.conn.commit()
            except Exception:
                pass

    def load(self, legacy_dir: Path) -> bool:
        """Open the DB (creating it if needed).  Returns True if DB already existed."""
        existed = (legacy_dir / DB_FILE).exists()
        self.open(legacy_dir)
        return existed
