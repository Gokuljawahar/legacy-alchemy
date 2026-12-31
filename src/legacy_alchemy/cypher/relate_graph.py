"""Canonical legacy-code graph stored in Relate.

SQLite owns workflow history. Relate owns parsed files, units, relationships,
data stores, dependencies, parse diagnostics, and the incremental parse cache.
An index is written to a temporary ``.rl`` file and atomically replaces the
previous graph only after Relate commits it completely.
"""

from __future__ import annotations

import json
import os
import sys
import time
import uuid
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import relate

from legacy_alchemy.cypher.models import (
    CachedFacts,
    DataStoreRef,
    DependencyInput,
    DependencyRow,
    EdgeInput,
    EdgeRow,
    EntityInput,
    EntityRow,
    FileInput,
    SourceFile,
)

GRAPH_FILE = "code.rl"
GRAPH_SCHEMA = 1
_LOCKED_AT = 1 << 16
_EDGE_KINDS = ("DEFINES", "IMPORTS", "INHERITS", "CALLS", "INCLUDES", "ACCESSES")
_BATCH = 5_000


class GraphError(RuntimeError):
    """The canonical Relate graph could not be written or read."""


@dataclass(frozen=True)
class GraphData:
    """One complete resolved project, ready to persist."""

    files: tuple[FileInput, ...]
    entities: tuple[tuple[str, EntityInput], ...]
    edges: tuple[EdgeInput, ...]
    dependencies: tuple[DependencyInput, ...]
    parse_errors: Mapping[str, str]


@dataclass(frozen=True)
class GraphSnapshot:
    """The graph records used by deterministic product queries."""

    generation: int
    files: tuple[SourceFile, ...]
    entities: tuple[EntityRow, ...]
    edges: tuple[EdgeRow, ...]
    data_stores: tuple[DataStoreRef, ...]
    dependencies: tuple[DependencyRow, ...]


@dataclass
class PreparedGraph:
    """A committed temporary graph waiting for its atomic rename."""

    path: Path
    temporary: Path
    generation: int
    _installed: bool = False

    def install(self) -> None:
        """Atomically make this graph the project's current graph."""
        try:
            os.replace(self.temporary, self.path)
        except OSError as exc:
            self.temporary.unlink(missing_ok=True)
            raise GraphError(
                f"could not replace {self.path.name}; close other programs using it "
                f"({exc})"
            ) from exc
        self._installed = True

    def discard(self) -> None:
        if not self._installed:
            self.temporary.unlink(missing_ok=True)


def graph_path(database_path: Path | None) -> Path:
    """The Relate graph beside a file-backed SQLite state database."""
    if database_path is None:
        raise GraphError("the legacy-code graph needs a file-backed state database")
    if database_path.name == "state.db":
        return database_path.with_name(GRAPH_FILE)
    return database_path.with_suffix(".rl")


def _holder(path: Path) -> str:
    try:
        pid = path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    return f" (process {pid})" if pid.isdigit() else ""


@contextmanager
def write_lock(path: Path) -> Iterator[None]:
    """Refuse a second index writer; an OS-released lock survives no crash."""
    lock_path = path.with_suffix(".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(lock_path, "a+b")  # noqa: SIM115 (held through the index)
    try:
        try:
            if sys.platform == "win32":
                import msvcrt

                handle.seek(_LOCKED_AT)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise GraphError(
                f"another index is writing {path.name}{_holder(lock_path)}; "
                "wait for it to finish and try again"
            ) from exc
        handle.seek(0)
        handle.truncate(0)
        handle.write(str(os.getpid()).encode("ascii"))
        handle.flush()
        try:
            yield
        finally:
            if sys.platform == "win32":
                import msvcrt

                handle.seek(_LOCKED_AT)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    finally:
        handle.close()


def generation_of(path: Path) -> int | None:
    """Return the canonical graph generation, or ``None`` if it is unusable."""
    if not path.is_file():
        return None
    try:
        conn = relate.connect(str(path), read_only=True)
    except Exception:
        return None
    try:
        rows = list(
            conn.execute(
                "MATCH (m:Meta {key: 'index'}) "
                "RETURN m.generation AS generation, m.schema AS schema",
                read_only=True,
            )
        )
    except Exception:
        return None
    finally:
        conn.close()
    if not rows or rows[0]["generation"] is None:
        return None
    if int(rows[0]["schema"] or 0) != GRAPH_SCHEMA:
        return None
    return int(rows[0]["generation"])


def cached_facts(path: Path) -> dict[str, CachedFacts]:
    """Cached parser output by path from the current Relate graph."""
    if generation_of(path) is None:
        return {}
    conn = relate.connect(str(path), read_only=True)
    try:
        rows = conn.execute(
            "MATCH (f:File) WHERE f.facts_json IS NOT NULL "
            "RETURN f.path AS path, f.sha256 AS sha256, "
            "f.parser_version AS parser_version, f.facts_json AS facts_json "
            "ORDER BY path",
            read_only=True,
        )
        return {
            str(row["path"]): CachedFacts(
                str(row["sha256"]),
                str(row["parser_version"]) if row["parser_version"] else None,
                json.loads(str(row["facts_json"])),
            )
            for row in rows
        }
    except Exception as exc:
        raise GraphError(f"could not read the parse cache from {path}: {exc}") from exc
    finally:
        conn.close()


def prepare(path: Path, project_id: int, data: GraphData) -> PreparedGraph:
    """Build a complete new graph without changing the current one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    for stale in path.parent.glob(f"{path.stem}.tmp-*{path.suffix}"):
        stale.unlink(missing_ok=True)
    generation = max((generation_of(path) or 0) + 1, time.time_ns())
    temporary = path.with_name(f"{path.stem}.tmp-{uuid.uuid4().hex}{path.suffix}")
    conn = relate.connect(str(temporary))
    try:
        conn.autocommit = False
        _write(conn, project_id, data, generation)
        conn.commit()
    except Exception as exc:
        try:
            conn.rollback()
        finally:
            conn.close()
            temporary.unlink(missing_ok=True)
        raise GraphError(f"could not build the Relate graph: {exc}") from exc
    conn.close()
    return PreparedGraph(path, temporary, generation)


def load(path: Path) -> GraphSnapshot:
    """Read the current canonical graph into deterministic plain records."""
    generation = generation_of(path)
    if generation is None:
        raise GraphError(f"{path} is missing or is not a current Relate graph")
    conn = relate.connect(str(path), read_only=True)
    try:
        files = tuple(_read_files(conn))
        entities = tuple(_read_entities(conn))
        edges = tuple(_read_edges(conn))
        stores = tuple(_read_data_stores(conn))
        dependencies = tuple(_read_dependencies(conn))
    except Exception as exc:
        raise GraphError(f"could not read the Relate graph {path}: {exc}") from exc
    finally:
        conn.close()
    return GraphSnapshot(generation, files, entities, edges, stores, dependencies)


def run(path: Path, statement: str, params: dict[str, Any]) -> list[dict[str, Any]]:
    """Run a read-only Cypher statement on the canonical graph."""
    if generation_of(path) is None:
        raise GraphError(f"{path} is missing or is not a current Relate graph")
    conn = relate.connect(str(path), read_only=True)
    try:
        return [dict(row) for row in conn.execute(statement, params, read_only=True)]
    finally:
        conn.close()


def _chunks(rows: Sequence[dict[str, Any]]) -> Iterator[Sequence[dict[str, Any]]]:
    for start in range(0, len(rows), _BATCH):
        yield rows[start : start + _BATCH]


def _many(conn: Any, statement: str, rows: Sequence[dict[str, Any]]) -> None:
    for batch in _chunks(rows):
        conn.execute(statement, {"rows": list(batch)})


def _dumps(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def _entity_key(node_id: str) -> str:
    return f"entity:{node_id}"


def _file_key(path: str) -> str:
    return f"file:{path}"


def _store_key(store: DataStoreRef) -> str:
    return f"store:{store.kind}:{store.qualifier}:{store.name}"


def _local_name(entity: EntityInput, module_name: str) -> str:
    prefix = module_name + "."
    if entity.qualified_name.startswith(prefix):
        return entity.qualified_name[len(prefix) :]
    return entity.qualified_name


def _write(conn: Any, project_id: int, data: GraphData, generation: int) -> None:
    for statement in (
        "CREATE CONSTRAINT file_key_unique IF NOT EXISTS FOR (f:File) REQUIRE "
        "f.key IS UNIQUE",
        "CREATE CONSTRAINT entity_key_unique IF NOT EXISTS FOR (e:Entity) REQUIRE "
        "e.key IS UNIQUE",
        "CREATE CONSTRAINT store_key_unique IF NOT EXISTS FOR (d:DataStore) REQUIRE "
        "d.key IS UNIQUE",
        "CREATE CONSTRAINT reference_key_unique IF NOT EXISTS FOR (r:Reference) "
        "REQUIRE r.key IS UNIQUE",
        "CREATE INDEX file_path IF NOT EXISTS FOR (f:File) ON (f.path)",
        "CREATE INDEX file_language IF NOT EXISTS FOR (f:File) ON (f.language)",
        "CREATE INDEX entity_node_id IF NOT EXISTS FOR (e:Entity) ON (e.node_id)",
        "CREATE INDEX symbol_name IF NOT EXISTS FOR (s:Symbol) ON (s.name)",
    ):
        conn.execute(statement)

    now = datetime.now(UTC).isoformat()
    sorted_files = sorted(data.files, key=lambda file: file.path)
    file_ids = {file.path: number for number, file in enumerate(sorted_files, 1)}
    file_rows = [
        {
            "key": _file_key(file.path),
            "project_id": project_id,
            "row_id": file_ids[file.path],
            "path": file.path,
            "language": file.language,
            "sha256": file.sha256,
            "lines": file.lines,
            "size_bytes": file.size_bytes,
            "parser": file.parser,
            "parser_version": file.parser_version,
            "parse_status": file.parse_status,
            "parse_error": data.parse_errors.get(file.path, ""),
            "diagnostics_json": _dumps(list(file.diagnostics)),
            "facts_json": _dumps(file.facts) if file.facts is not None else None,
            "parsed_at": now,
        }
        for file in sorted_files
    ]
    _many(
        conn,
        """
        UNWIND $rows AS r
        CREATE (:File {key: r.key, project_id: r.project_id, row_id: r.row_id,
            path: r.path, language: r.language, sha256: r.sha256, lines: r.lines,
            size_bytes: r.size_bytes, parser: r.parser,
            parser_version: r.parser_version, parse_status: r.parse_status,
            parse_error: r.parse_error, diagnostics_json: r.diagnostics_json,
            facts_json: r.facts_json, parsed_at: r.parsed_at})
        """,
        file_rows,
    )

    ordered_entities = list(data.entities)
    entity_ids = {
        entity.node_id: number
        for number, (_path, entity) in enumerate(ordered_entities, 1)
    }
    module_names = {
        path: entity.qualified_name
        for path, entity in ordered_entities
        if entity.kind == "module"
    }
    entity_rows: list[dict[str, Any]] = []
    for path, entity in ordered_entities:
        if (
            entity.parent_node_id is not None
            and entity.parent_node_id not in entity_ids
        ):
            raise GraphError(
                f"entity {entity.node_id!r} has unknown parent "
                f"{entity.parent_node_id!r}"
            )
        local = _local_name(entity, module_names.get(path, ""))
        entity_rows.append(
            {
                "key": _entity_key(entity.node_id),
                "project_id": project_id,
                "row_id": entity_ids[entity.node_id],
                "file_id": file_ids[path],
                "path": path,
                "node_id": entity.node_id,
                "public_id": f"{path}::{local}",
                "kind": entity.kind,
                "name": entity.name,
                "qualified_name": entity.qualified_name,
                "qualname": local,
                "parent_row_id": (
                    entity_ids[entity.parent_node_id]
                    if entity.parent_node_id is not None
                    else None
                ),
                "start_line": entity.start_line,
                "end_line": entity.end_line,
                "signature": entity.signature,
                "docstring": entity.docstring,
                "decorators": list(entity.decorators),
                "spelling": entity.spelling,
            }
        )
    modules = [
        {**row, "file_key": _file_key(str(row["path"]))}
        for row in entity_rows
        if row["kind"] == "module"
    ]
    symbols = [row for row in entity_rows if row["kind"] != "module"]
    properties = """key: r.key, project_id: r.project_id,
            row_id: r.row_id, file_id: r.file_id, path: r.path,
            node_id: r.node_id, id: r.public_id, kind: r.kind, name: r.name,
            qualified_name: r.qualified_name, qualname: r.qualname,
            parent_row_id: r.parent_row_id, start_line: r.start_line,
            end_line: r.end_line, signature: r.signature,
            docstring: r.docstring, decorators: r.decorators,
            spelling: r.spelling"""
    _many(
        conn,
        f"""
        UNWIND $rows AS r
        CREATE (module:Entity:Module {{{properties}}})
        WITH module, r
        MATCH (file:File {{key: r.file_key}})
        CREATE (file)-[:DEFINES]->(module)
        """,
        modules,
    )
    _many(
        conn,
        f"""
        UNWIND $rows AS r
        CREATE (:Entity:Symbol {{{properties}}})
        """,
        symbols,
    )

    stores = sorted(
        {edge.dst_store for edge in data.edges if edge.dst_store is not None}
    )
    store_rows = [
        {
            "key": _store_key(store),
            "project_id": project_id,
            "kind": store.kind,
            "name": store.name,
            "qualifier": store.qualifier,
        }
        for store in stores
    ]
    _many(
        conn,
        """
        UNWIND $rows AS r
        CREATE (:DataStore {key: r.key, project_id: r.project_id,
            kind: r.kind, store_kind: r.kind, name: r.name,
            qualifier: r.qualifier})
        """,
        store_rows,
    )

    edge_rows: list[dict[str, Any]] = []
    unresolved_by_source: dict[str, list[list[Any]]] = {}
    entity_by_id = {entity.node_id: (path, entity) for path, entity in data.entities}
    for edge_id, edge in enumerate(data.edges, 1):
        if edge.dst_node_id is not None:
            target_key = _entity_key(edge.dst_node_id)
            target_label = "Entity"
        elif edge.dst_store is not None:
            target_key = _store_key(edge.dst_store)
            target_label = "DataStore"
        else:
            unresolved_by_source.setdefault(edge.src_node_id, []).append(
                [
                    edge_id,
                    edge.kind,
                    edge.dst_ref,
                    edge.line,
                    edge.reason,
                    list(edge.candidates),
                    edge.op,
                ]
            )
            continue
        edge_rows.append(
            {
                "edge_id": edge_id,
                "src_node_id": edge.src_node_id,
                "dst_node_id": edge.dst_node_id,
                "src_key": _entity_key(edge.src_node_id),
                "dst_key": target_key,
                "target_label": target_label,
                "dst_ref": edge.dst_ref,
                "line": edge.line,
                "resolution": edge.resolution,
                "reason": edge.reason,
                "candidates": list(edge.candidates),
                "op": edge.op,
                "kind": edge.kind,
            }
        )
    unresolved_rows = [
        {"key": _entity_key(source), "edges_json": _dumps(edges)}
        for source, edges in sorted(unresolved_by_source.items())
    ]
    _many(
        conn,
        """
        UNWIND $rows AS r
        MATCH (source:Entity {key: r.key})
        SET source.unresolved_edges_json = r.edges_json
        """,
        unresolved_rows,
    )
    for kind in _EDGE_KINDS:
        for target_label in ("Entity", "DataStore"):
            rows = [
                row
                for row in edge_rows
                if row["kind"] == kind and row["target_label"] == target_label
            ]
            _many(
                conn,
                f"""
                UNWIND $rows AS r
                MATCH (s:Entity {{key: r.src_key}}),
                      (d:{target_label} {{key: r.dst_key}})
                CREATE (s)-[:{kind} {{edge_id: r.edge_id,
                    dst_ref: r.dst_ref, line: r.line,
                    resolution: r.resolution, reason: r.reason,
                    candidates: r.candidates, op: r.op}}]->(d)
                """,
                rows,
            )

    include_pairs = sorted(
        {
            (
                _file_key(entity_by_id[edge.src_node_id][0]),
                _file_key(entity_by_id[edge.dst_node_id][0]),
            )
            for edge in data.edges
            if edge.kind == "INCLUDES"
            and edge.dst_node_id is not None
            and edge.src_node_id in entity_by_id
            and edge.dst_node_id in entity_by_id
            and entity_by_id[edge.src_node_id][0] != entity_by_id[edge.dst_node_id][0]
        }
    )
    _many(
        conn,
        """
        UNWIND $rows AS r
        MATCH (a:File {key: r.src}), (b:File {key: r.dst})
        CREATE (a)-[:INCLUDES {projection: true}]->(b)
        """,
        [{"src": src, "dst": dst} for src, dst in include_pairs],
    )

    module_calls = []
    for row in edge_rows:
        source = entity_by_id.get(str(row["src_node_id"]))
        target = entity_by_id.get(str(row["dst_node_id"] or ""))
        if row["kind"] != "CALLS" or source is None or target is None:
            continue
        if source[1].kind == "module" and target[1].kind != "module":
            module_calls.append(
                {
                    **row,
                    "src_key": _file_key(source[0]),
                    "dst_key": _entity_key(target[1].node_id),
                }
            )
    _many(
        conn,
        """
        UNWIND $rows AS r
        MATCH (a:File {key: r.src_key}), (b:Symbol {key: r.dst_key})
        CREATE (a)-[:CALLS {projection: true, dst_ref: r.dst_ref,
            line: r.line, lines: [r.line], count: 1,
            resolution: r.resolution, reason: r.reason}]->(b)
        """,
        module_calls,
    )

    dependency_rows: list[dict[str, Any]] = []
    dependency_refs: list[dict[str, Any]] = []
    for number, dep in enumerate(data.dependencies, 1):
        if dep.target_path is not None:
            target_key = _file_key(dep.target_path)
            target_label = "File"
        else:
            target_key = f"dependency:{number}"
            target_label = "Reference"
            dependency_refs.append(
                {
                    "key": target_key,
                    "project_id": project_id,
                    "target": dep.target,
                }
            )
        dependency_rows.append(
            {
                "project_id": project_id,
                "src_key": _file_key(dep.source_path),
                "dst_key": target_key,
                "target_label": target_label,
                "target": dep.target,
                "kind": dep.kind,
                "line": dep.line,
                "resolution": dep.resolution,
                "target_path": dep.target_path,
            }
        )
    _many(
        conn,
        """
        UNWIND $rows AS r
        CREATE (:Reference:DependencyTarget {key: r.key,
            project_id: r.project_id, text: r.target})
        """,
        dependency_refs,
    )
    for target_label in ("File", "Reference"):
        rows = [row for row in dependency_rows if row["target_label"] == target_label]
        _many(
            conn,
            f"""
            UNWIND $rows AS r
            MATCH (a:File {{key: r.src_key}}),
                  (b:{target_label} {{key: r.dst_key}})
            CREATE (a)-[:DEPENDS_ON {{project_id: r.project_id,
                target: r.target, kind: r.kind, line: r.line,
                resolution: r.resolution, target_path: r.target_path}}]->(b)
            """,
            rows,
        )

    conn.execute(
        "CREATE (:Meta {key: 'index', project_id: $pid, generation: $generation, "
        "schema: $schema, files: $files, entities: $entities, edges: $edges})",
        {
            "pid": project_id,
            "generation": generation,
            "schema": GRAPH_SCHEMA,
            "files": len(file_rows),
            "entities": len(entity_rows),
            "edges": len(data.edges),
        },
    )


def _read_files(conn: Any) -> list[SourceFile]:
    rows = conn.execute(
        """
        MATCH (f:File)
        RETURN f.row_id AS row_id, f.project_id AS project_id, f.path AS path,
            f.language AS language, f.sha256 AS sha256, f.lines AS lines,
            f.size_bytes AS size_bytes, f.parser AS parser,
            f.parser_version AS parser_version, f.parse_status AS parse_status,
            f.diagnostics_json AS diagnostics_json, f.parsed_at AS parsed_at
        ORDER BY path
        """,
        read_only=True,
    )
    return [
        SourceFile(
            int(row["row_id"]),
            int(row["project_id"]),
            str(row["path"]),
            str(row["language"]),
            str(row["sha256"]),
            int(row["lines"]),
            int(row["size_bytes"]),
            str(row["parser"]) if row["parser"] else None,
            str(row["parser_version"]) if row["parser_version"] else None,
            str(row["parse_status"]),  # type: ignore[arg-type]
            tuple(json.loads(str(row["diagnostics_json"]))),
            str(row["parsed_at"]) if row["parsed_at"] else None,
        )
        for row in rows
    ]


def _read_entities(conn: Any) -> list[EntityRow]:
    rows = conn.execute(
        """
        MATCH (e:Entity)
        RETURN e.row_id AS row_id, e.project_id AS project_id,
            e.file_id AS file_id, e.path AS path, e.node_id AS node_id,
            e.kind AS kind, e.name AS name, e.qualified_name AS qualified_name,
            e.parent_row_id AS parent_row_id, e.start_line AS start_line,
            e.end_line AS end_line, e.signature AS signature,
            e.docstring AS docstring, e.decorators AS decorators,
            e.spelling AS spelling
        ORDER BY row_id
        """,
        read_only=True,
    )
    return [
        EntityRow(
            int(row["row_id"]),
            int(row["project_id"]),
            int(row["file_id"]),
            str(row["path"]),
            str(row["node_id"]),
            str(row["kind"]),
            str(row["name"]),
            str(row["qualified_name"]),
            int(row["parent_row_id"]) if row["parent_row_id"] is not None else None,
            int(row["start_line"]),
            int(row["end_line"]),
            str(row["signature"]) if row["signature"] is not None else None,
            str(row["docstring"]) if row["docstring"] is not None else None,
            tuple(str(value) for value in (row["decorators"] or [])),
            str(row["spelling"]) if row["spelling"] is not None else None,
        )
        for row in rows
    ]


def _read_edges(conn: Any) -> list[EdgeRow]:
    out: list[EdgeRow] = []
    for kind in _EDGE_KINDS:
        rows = conn.execute(
            f"""
            MATCH (s:Entity)-[r:{kind}]->(d)
            RETURN r.edge_id AS edge_id, s.project_id AS project_id,
                s.node_id AS src_node_id, d.node_id AS dst_node_id,
                d.store_kind AS store_kind, d.name AS store_name,
                d.qualifier AS store_qualifier, r.dst_ref AS dst_ref,
                r.line AS line, r.resolution AS resolution,
                r.reason AS reason, r.candidates AS candidates, r.op AS op
            ORDER BY edge_id
            """,
            read_only=True,
        )
        for row in rows:
            store = (
                DataStoreRef(
                    str(row["store_kind"]),
                    str(row["store_name"]),
                    str(row["store_qualifier"] or ""),
                )
                if row["store_kind"] is not None
                else None
            )
            out.append(
                EdgeRow(
                    int(row["edge_id"]),
                    int(row["project_id"]),
                    kind,  # type: ignore[arg-type]
                    str(row["src_node_id"]),
                    str(row["dst_node_id"]) if row["dst_node_id"] is not None else None,
                    str(row["dst_ref"]),
                    int(row["line"]),
                    str(row["resolution"]),  # type: ignore[arg-type]
                    str(row["reason"]),
                    tuple(str(value) for value in (row["candidates"] or [])),
                    store,
                    str(row["op"]) if row["op"] is not None else None,  # type: ignore[arg-type]
                )
            )
    unresolved = conn.execute(
        "MATCH (source:Entity) WHERE source.unresolved_edges_json IS NOT NULL "
        "RETURN source.project_id AS project_id, source.node_id AS src_node_id, "
        "source.unresolved_edges_json AS edges_json",
        read_only=True,
    )
    for row in unresolved:
        for packed in json.loads(str(row["edges_json"])):
            edge_id, kind, dst_ref, line, reason, candidates, op = packed
            out.append(
                EdgeRow(
                    int(edge_id),
                    int(row["project_id"]),
                    str(kind),  # type: ignore[arg-type]
                    str(row["src_node_id"]),
                    None,
                    str(dst_ref),
                    int(line),
                    "unresolved",
                    str(reason),
                    tuple(str(value) for value in candidates),
                    None,
                    str(op) if op is not None else None,  # type: ignore[arg-type]
                )
            )
    return sorted(out, key=lambda edge: edge.id)


def _read_data_stores(conn: Any) -> list[DataStoreRef]:
    rows = conn.execute(
        "MATCH (d:DataStore) RETURN d.kind AS kind, d.name AS name, "
        "d.qualifier AS qualifier ORDER BY kind, name, qualifier",
        read_only=True,
    )
    return [
        DataStoreRef(str(row["kind"]), str(row["name"]), str(row["qualifier"] or ""))
        for row in rows
    ]


def _read_dependencies(conn: Any) -> list[DependencyRow]:
    rows = conn.execute(
        """
        MATCH (a:File)-[r:DEPENDS_ON]->(b)
        RETURN a.path AS source_path, r.target AS target, r.kind AS kind,
            r.target_path AS target_path, r.line AS line,
            r.resolution AS resolution
        ORDER BY source_path, line
        """,
        read_only=True,
    )
    return [
        DependencyRow(
            str(row["source_path"]),
            str(row["target"]),
            str(row["kind"]),  # type: ignore[arg-type]
            str(row["target_path"]) if row["target_path"] is not None else None,
            int(row["line"]),
            str(row["resolution"]),  # type: ignore[arg-type]
        )
        for row in rows
    ]
