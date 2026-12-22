"""The relate export: the SQLite index as a Cypher graph (decision A3).

SQLite is the source of truth. This file is a derived copy that exists only so
`la_graph_cypher` (and, until task 14, the role lenses) can run Cypher. It is
rebuilt whenever the index generation it was made from is behind the store's,
so it can be deleted at any time.

Schema (the one `la_graph_cypher` documents):

    (:File {path, language, lines, sha256, size_bytes, imports,
            external_imports, parse_error, parse_status})
    (:Symbol {id, path, name, qualname, kind, start_line, end_line})
    (:File)-[:DEFINES]->(:Symbol)
    (:File)-[:IMPORTS]->(:File)          internal module imports
    (:File)-[:INCLUDES]->(:File)         COBOL COPY and other textual includes
    (:Symbol|File)-[:CALLS {lines, count, resolution}]->(:Symbol)
    (:Meta {key: 'export', generation}), (:Meta {key: 'resolution', ...})

Only this module imports `relate`.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import relate

GRAPH_FILE = "code.rl"


class ExportError(RuntimeError):
    """The export could not be built or read."""


def generation_of(path: Path) -> int | None:
    """The index generation *path* was built from, or None if unknown."""
    if not path.exists():
        return None
    try:
        conn = relate.connect(str(path), read_only=True)
    except Exception:
        return None
    try:
        rows = list(
            conn.execute("MATCH (m:Meta {key: 'export'}) RETURN m.generation AS g")
        )
    except Exception:
        return None
    finally:
        conn.close()
    return int(rows[0]["g"]) if rows and rows[0]["g"] is not None else None


def build(path: Path, rows: dict[str, list[dict[str, Any]]], generation: int) -> None:
    """Write the export to *path*, replacing it only once it is complete."""
    # relate treats a name that does not end in .rl as a directory store
    tmp = path.with_name(f"{path.stem}.tmp-{os.getpid()}{path.suffix}")
    if tmp.exists():
        tmp.unlink()
    conn = relate.connect(str(tmp))
    try:
        conn.autocommit = False
        _write(conn, rows, generation)
        conn.commit()
    except Exception as exc:
        conn.rollback()
        conn.close()
        tmp.unlink(missing_ok=True)
        raise ExportError(f"could not build the Cypher export: {exc}") from exc
    conn.close()
    try:
        os.replace(tmp, path)
    except OSError as exc:  # Windows: a reader still has the old file open
        tmp.unlink(missing_ok=True)
        raise ExportError(
            f"could not replace {path.name}; close other programs using it ({exc})"
        ) from exc


def run(path: Path, statement: str, params: dict[str, Any]) -> list[dict[str, Any]]:
    """Run read-only Cypher on the export."""
    conn = relate.connect(str(path), read_only=True)
    try:
        return [dict(r) for r in conn.execute(statement, params)]
    finally:
        conn.close()


def _write(conn: Any, rows: dict[str, list[dict[str, Any]]], generation: int) -> None:
    for stmt in (
        "CREATE CONSTRAINT file_path_unique IF NOT EXISTS FOR (f:File) REQUIRE "
        "f.path IS UNIQUE",
        "CREATE CONSTRAINT symbol_id_unique IF NOT EXISTS FOR (s:Symbol) REQUIRE "
        "s.id IS UNIQUE",
        "CREATE INDEX file_language IF NOT EXISTS FOR (f:File) ON (f.language)",
        "CREATE INDEX symbol_name IF NOT EXISTS FOR (s:Symbol) ON (s.name)",
    ):
        conn.execute(stmt)
    conn.execute(
        """
        UNWIND $rows AS r
        CREATE (:File {path: r.path, language: r.language, lines: r.lines,
                       sha256: r.sha256, size_bytes: r.size_bytes,
                       imports: r.imports, external_imports: r.external_imports,
                       parse_error: r.parse_error, parse_status: r.parse_status})
        """,
        {"rows": rows["files"]},
    )
    if rows["symbols"]:
        conn.execute(
            """
            UNWIND $rows AS r
            MATCH (f:File {path: r.path})
            CREATE (f)-[:DEFINES]->(:Symbol {id: r.id, path: r.path, name: r.name,
                qualname: r.qualname, kind: r.kind, start_line: r.start_line,
                end_line: r.end_line})
            """,
            {"rows": rows["symbols"]},
        )
    for kind in ("IMPORTS", "INCLUDES"):
        if rows[kind.lower()]:
            conn.execute(
                f"""
                UNWIND $rows AS r
                MATCH (a:File {{path: r.src}}), (b:File {{path: r.dst}})
                CREATE (a)-[:{kind}]->(b)
                """,
                {"rows": rows[kind.lower()]},
            )
    for label, rows_key in (
        ("Symbol {id: r.src}", "calls"),
        ("File {path: r.src}", "module_calls"),
    ):
        if rows[rows_key]:
            conn.execute(
                f"""
                UNWIND $rows AS r
                MATCH (a:{label}), (b:Symbol {{id: r.dst}})
                CREATE (a)-[:CALLS {{lines: r.lines, count: r.count,
                                     resolution: r.resolution}}]->(b)
                """,
                {"rows": rows[rows_key]},
            )
    meta = rows["meta"][0]
    conn.execute(
        "CREATE (:Meta {key: 'resolution', calls_total: $total, "
        "calls_resolved: $resolved})",
        {"total": meta["calls_total"], "resolved": meta["calls_resolved"]},
    )
    conn.execute("CREATE (:Meta {key: 'export', generation: $g})", {"g": generation})
