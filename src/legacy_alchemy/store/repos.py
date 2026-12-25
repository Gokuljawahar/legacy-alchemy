"""SQLite implementations of the repository protocols.

All SQL for the application tables lives in this module, parameterised with `?`.
Values are never formatted into a statement; the only text interpolated is a
fixed column list or a count of placeholders. Repositories do not commit: they
write into the store's current transaction.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from legacy_alchemy.store.models import (
    AgentRun,
    CachedFacts,
    CitationInput,
    CostRow,
    Counts,
    DataStoreRef,
    Decision,
    DecisionKind,
    DependencyInput,
    DependencyRow,
    EdgeInput,
    EdgeKind,
    EdgeRow,
    EntityInput,
    EntityKind,
    EntityRow,
    FileInput,
    Project,
    ReviewRow,
    RuleInput,
    RunStatus,
    SourceFile,
    SpecRow,
    SpecStatus,
    StoreError,
    Task,
    TaskStatus,
)

Clock = Callable[[], str]


def _dumps(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def _like(text: str) -> str:
    """Escape LIKE wildcards so user text is matched literally (ESCAPE '\\')."""
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


class _Repo:
    def __init__(self, conn: sqlite3.Connection, clock: Clock) -> None:
        self._conn = conn
        self._clock = clock

    def _one(self, sql: str, params: Sequence[Any] = ()) -> sqlite3.Row | None:
        row: sqlite3.Row | None = self._conn.execute(sql, params).fetchone()
        return row

    def _all(self, sql: str, params: Sequence[Any] = ()) -> list[sqlite3.Row]:
        return list(self._conn.execute(sql, params).fetchall())


# -- projects -------------------------------------------------------------------


class SqliteProjects(_Repo):
    _COLS = "id, name, root_path, source_root, created_at"

    @staticmethod
    def _map(r: sqlite3.Row) -> Project:
        return Project(
            r["id"], r["name"], r["root_path"], r["source_root"], r["created_at"]
        )

    def create(self, name: str, root_path: str, source_root: str = "") -> Project:
        try:
            cur = self._conn.execute(
                "INSERT INTO projects (name, root_path, source_root, created_at) "
                "VALUES (?, ?, ?, ?)",
                (name, root_path, source_root, self._clock()),
            )
        except sqlite3.IntegrityError as exc:
            raise StoreError(f"A project already exists for {root_path!r}") from exc
        project = self.get(int(cur.lastrowid or 0))
        assert project is not None
        return project

    def get(self, project_id: int) -> Project | None:
        row = self._one(
            f"SELECT {self._COLS} FROM projects WHERE id = ?", (project_id,)
        )
        return self._map(row) if row else None

    def get_by_root(self, root_path: str) -> Project | None:
        row = self._one(
            f"SELECT {self._COLS} FROM projects WHERE root_path = ?", (root_path,)
        )
        return self._map(row) if row else None

    def ensure(self, name: str, root_path: str, source_root: str = "") -> Project:
        existing = self.get_by_root(root_path)
        if existing is not None:
            if existing.source_root != source_root or existing.name != name:
                self._conn.execute(
                    "UPDATE projects SET name = ?, source_root = ? WHERE id = ?",
                    (name, source_root, existing.id),
                )
                refreshed = self.get(existing.id)
                assert refreshed is not None
                return refreshed
            return existing
        return self.create(name, root_path, source_root)


# -- files ----------------------------------------------------------------------


class SqliteFiles(_Repo):
    _COLS = (
        "id, project_id, path, language, sha256, lines, size_bytes, parser, "
        "parser_version, parse_status, diagnostics_json, parsed_at"
    )

    @staticmethod
    def _map(r: sqlite3.Row) -> SourceFile:
        return SourceFile(
            r["id"],
            r["project_id"],
            r["path"],
            r["language"],
            r["sha256"],
            r["lines"],
            r["size_bytes"],
            r["parser"],
            r["parser_version"],
            r["parse_status"],
            tuple(json.loads(r["diagnostics_json"])),
            r["parsed_at"],
        )

    def upsert(self, project_id: int, file: FileInput) -> SourceFile:
        try:
            self._upsert(project_id, file)
        except sqlite3.IntegrityError as exc:
            raise StoreError(f"Cannot store file {file.path!r}: {exc}") from exc
        saved = self.get(project_id, file.path)
        assert saved is not None
        return saved

    def _upsert(self, project_id: int, file: FileInput) -> None:
        self._conn.execute(
            "INSERT INTO source_files (project_id, path, language, sha256, lines, "
            "size_bytes, parser, parser_version, parse_status, diagnostics_json, "
            "parsed_at, facts_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (project_id, path) DO UPDATE SET language = "
            "excluded.language, "
            "sha256 = excluded.sha256, lines = excluded.lines, "
            "size_bytes = excluded.size_bytes, parser = excluded.parser, "
            "parser_version = excluded.parser_version, parse_status = "
            "excluded.parse_status, "
            "diagnostics_json = excluded.diagnostics_json, parsed_at = "
            "excluded.parsed_at, facts_json = excluded.facts_json",
            (
                project_id,
                file.path,
                file.language,
                file.sha256,
                file.lines,
                file.size_bytes,
                file.parser,
                file.parser_version,
                file.parse_status,
                _dumps(list(file.diagnostics)),
                self._clock(),
                _dumps(file.facts) if file.facts is not None else None,
            ),
        )

    def get(self, project_id: int, path: str) -> SourceFile | None:
        row = self._one(
            f"SELECT {self._COLS} FROM source_files WHERE project_id = ? AND path = ?",
            (project_id, path),
        )
        return self._map(row) if row else None

    def for_project(self, project_id: int) -> list[SourceFile]:
        rows = self._all(
            f"SELECT {self._COLS} FROM source_files WHERE project_id = ? ORDER BY path",
            (project_id,),
        )
        return [self._map(r) for r in rows]

    def delete(self, project_id: int, path: str) -> bool:
        cur = self._conn.execute(
            "DELETE FROM source_files WHERE project_id = ? AND path = ?",
            (project_id, path),
        )
        return cur.rowcount > 0

    def hashes(self, project_id: int) -> dict[str, str]:
        rows = self._all(
            "SELECT path, sha256 FROM source_files WHERE project_id = ? ORDER BY path",
            (project_id,),
        )
        return {r["path"]: r["sha256"] for r in rows}

    def cached_facts(self, project_id: int) -> dict[str, CachedFacts]:
        """Cached parse results by path, for files that have one."""
        rows = self._all(
            "SELECT path, sha256, parser_version, facts_json FROM source_files "
            "WHERE project_id = ? AND facts_json IS NOT NULL ORDER BY path",
            (project_id,),
        )
        return {
            r["path"]: CachedFacts(
                r["sha256"], r["parser_version"], json.loads(r["facts_json"])
            )
            for r in rows
        }

    def partial(self, project_id: int) -> list[SourceFile]:
        rows = self._all(
            f"SELECT {self._COLS} FROM source_files "
            "WHERE project_id = ? AND parse_status = 'partial' ORDER BY path",
            (project_id,),
        )
        return [self._map(r) for r in rows]


# -- entities -------------------------------------------------------------------


class SqliteEntities(_Repo):
    _SELECT = (
        "SELECT e.id, e.project_id, e.file_id, f.path, e.node_id, e.kind, e.name, "
        "e.qualified_name, e.parent_id, e.start_line, e.end_line, e.signature, "
        "e.docstring, e.decorators_json, e.spelling "
        "FROM entities e JOIN source_files f ON f.id = e.file_id "
    )

    @staticmethod
    def _map(r: sqlite3.Row) -> EntityRow:
        return EntityRow(
            r["id"],
            r["project_id"],
            r["file_id"],
            r["path"],
            r["node_id"],
            r["kind"],
            r["name"],
            r["qualified_name"],
            r["parent_id"],
            r["start_line"],
            r["end_line"],
            r["signature"],
            r["docstring"],
            tuple(json.loads(r["decorators_json"])),
            r["spelling"],
        )

    def replace_for_file(
        self, project_id: int, file_id: int, entities: Sequence[EntityInput]
    ) -> None:
        owner = self._one(
            "SELECT project_id FROM source_files WHERE id = ?", (file_id,)
        )
        if owner is None or owner["project_id"] != project_id:
            raise StoreError(f"File {file_id} does not belong to project {project_id}")
        self._conn.execute("DELETE FROM entities WHERE file_id = ?", (file_id,))
        ids: dict[str, int] = {}
        for e in entities:
            parent_id = None
            if e.parent_node_id is not None:
                if e.parent_node_id not in ids:
                    raise StoreError(
                        f"Entity {e.node_id!r}: parent {e.parent_node_id!r} must come "
                        "before it in the same file"
                    )
                parent_id = ids[e.parent_node_id]
            try:
                cur = self._conn.execute(
                    "INSERT INTO entities (project_id, file_id, node_id, kind, name, "
                    "qualified_name, parent_id, start_line, end_line, signature, "
                    "docstring, decorators_json, spelling) VALUES (?, ?, ?, ?, ?, ?, "
                    "?, ?, ?, ?, ?, ?, ?)",
                    (
                        project_id,
                        file_id,
                        e.node_id,
                        e.kind,
                        e.name,
                        e.qualified_name,
                        parent_id,
                        e.start_line,
                        e.end_line,
                        e.signature,
                        e.docstring,
                        _dumps(list(e.decorators)),
                        e.spelling,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise StoreError(f"Cannot store entity {e.node_id!r}: {exc}") from exc
            ids[e.node_id] = int(cur.lastrowid or 0)

    def get_by_node_id(self, project_id: int, node_id: str) -> EntityRow | None:
        row = self._one(
            self._SELECT + "WHERE e.project_id = ? AND e.node_id = ?",
            (project_id, node_id),
        )
        return self._map(row) if row else None

    def list_for_file(self, file_id: int) -> list[EntityRow]:
        rows = self._all(self._SELECT + "WHERE e.file_id = ? ORDER BY e.id", (file_id,))
        return [self._map(r) for r in rows]

    def find(
        self,
        project_id: int,
        text: str,
        kinds: Sequence[EntityKind] = (),
        limit: int = 20,
    ) -> list[EntityRow]:
        pattern = _like(text)
        sql = (
            self._SELECT
            + "WHERE e.project_id = ? AND (e.name LIKE ? ESCAPE '\\' "
            + "OR e.qualified_name LIKE ? ESCAPE '\\')"
        )
        params: list[Any] = [project_id, pattern, pattern]
        if kinds:
            sql += " AND e.kind IN (" + ",".join("?" * len(kinds)) + ")"
            params += list(kinds)
        # exact name first, then shorter qualified names, then stable by id
        sql += " ORDER BY (e.name = ?) DESC, length(e.qualified_name), e.id LIMIT ?"
        params += [text, limit]
        return [self._map(r) for r in self._all(sql, params)]

    def counts(self, project_id: int) -> Counts:
        rows = self._all(
            "SELECT kind, COUNT(*) AS n FROM entities WHERE project_id = ? GROUP BY "
            "kind",
            (project_id,),
        )
        return Counts({r["kind"]: r["n"] for r in rows})


# -- edges ----------------------------------------------------------------------


class SqliteEdges(_Repo):
    _SELECT = (
        "SELECT g.id, g.project_id, g.kind, s.node_id AS src_node_id, "
        "d.node_id AS dst_node_id, g.dst_ref, g.line, g.resolution, g.reason, "
        "g.candidates_json, g.op, ds.kind AS store_kind, ds.name AS store_name, "
        "ds.qualifier AS store_qualifier FROM edges g "
        "JOIN entities s ON s.id = g.src_entity_id "
        "LEFT JOIN entities d ON d.id = g.dst_entity_id "
        "LEFT JOIN data_stores ds ON ds.id = g.dst_store_id "
    )

    @staticmethod
    def _map(r: sqlite3.Row) -> EdgeRow:
        return EdgeRow(
            r["id"],
            r["project_id"],
            r["kind"],
            r["src_node_id"],
            r["dst_node_id"],
            r["dst_ref"],
            r["line"],
            r["resolution"],
            r["reason"],
            tuple(json.loads(r["candidates_json"])),
            (
                DataStoreRef(r["store_kind"], r["store_name"], r["store_qualifier"])
                if r["store_kind"] is not None
                else None
            ),
            r["op"],
        )

    def replace_all(self, project_id: int, edges: Sequence[EdgeInput]) -> None:
        """Replace every edge of the project (resolution is whole-project).

        Data stores are replaced with them: afterwards the project has exactly
        the stores its ACCESSES edges name.
        """
        ids = {
            r["node_id"]: r["id"]
            for r in self._all(
                "SELECT node_id, id FROM entities WHERE project_id = ?", (project_id,)
            )
        }
        for e in edges:
            if e.src_node_id not in ids:
                raise StoreError(f"Edge source {e.src_node_id!r} is not an entity")
            if e.dst_node_id is not None and e.dst_node_id not in ids:
                raise StoreError(f"Edge target {e.dst_node_id!r} is not an entity")
        self._conn.execute("DELETE FROM edges WHERE project_id = ?", (project_id,))
        self._conn.execute(
            "DELETE FROM data_stores WHERE project_id = ?", (project_id,)
        )
        store_ids: dict[DataStoreRef, int] = {}
        for ref in sorted({e.dst_store for e in edges if e.dst_store is not None}):
            try:
                cur = self._conn.execute(
                    "INSERT INTO data_stores (project_id, kind, name, qualifier) "
                    "VALUES (?, ?, ?, ?)",
                    (project_id, ref.kind, ref.name, ref.qualifier),
                )
            except sqlite3.IntegrityError as exc:
                raise StoreError(f"Cannot store data store {ref}: {exc}") from exc
            store_ids[ref] = int(cur.lastrowid or 0)
        rows: list[tuple[Any, ...]] = []
        for e in edges:
            rows.append(
                (
                    project_id,
                    e.kind,
                    ids[e.src_node_id],
                    ids[e.dst_node_id] if e.dst_node_id is not None else None,
                    e.dst_ref,
                    e.line,
                    e.resolution,
                    e.reason,
                    _dumps(list(e.candidates)),
                    store_ids[e.dst_store] if e.dst_store is not None else None,
                    e.op,
                )
            )
        try:
            self._conn.executemany(
                "INSERT INTO edges (project_id, kind, src_entity_id, dst_entity_id, "
                "dst_ref, line, resolution, reason, candidates_json, dst_store_id, op) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                rows,
            )
        except sqlite3.IntegrityError as exc:
            raise StoreError(f"Cannot store edges: {exc}") from exc

    def _directed(
        self, column: str, project_id: int, node_id: str, kind: EdgeKind | None
    ) -> list[EdgeRow]:
        sql = self._SELECT + f"WHERE g.project_id = ? AND {column}.node_id = ?"
        params: list[Any] = [project_id, node_id]
        if kind is not None:
            sql += " AND g.kind = ?"
            params.append(kind)
        sql += " ORDER BY g.line, g.id"
        return [self._map(r) for r in self._all(sql, params)]

    def outgoing(
        self, project_id: int, node_id: str, kind: EdgeKind | None = None
    ) -> list[EdgeRow]:
        return self._directed("s", project_id, node_id, kind)

    def incoming(
        self, project_id: int, node_id: str, kind: EdgeKind | None = None
    ) -> list[EdgeRow]:
        return self._directed("d", project_id, node_id, kind)

    def for_project(
        self, project_id: int, kinds: Sequence[EdgeKind] = ()
    ) -> list[EdgeRow]:
        """Every edge of the project (optionally of *kinds*), in id order."""
        sql = self._SELECT + "WHERE g.project_id = ?"
        params: list[Any] = [project_id]
        if kinds:
            sql += " AND g.kind IN (" + ",".join("?" * len(kinds)) + ")"
            params += list(kinds)
        return [self._map(r) for r in self._all(sql + " ORDER BY g.id", params)]

    def accessing(self, project_id: int, store: DataStoreRef) -> list[EdgeRow]:
        """ACCESSES edges into *store*, in source order."""
        rows = self._all(
            self._SELECT + "WHERE g.project_id = ? AND ds.kind = ? AND ds.name = ? "
            "AND ds.qualifier = ? ORDER BY s.node_id, g.line, g.id",
            (project_id, store.kind, store.name, store.qualifier),
        )
        return [self._map(r) for r in rows]

    def unresolved(self, project_id: int, reason: str | None = None) -> list[EdgeRow]:
        sql = self._SELECT + "WHERE g.project_id = ? AND g.resolution = 'unresolved'"
        params: list[Any] = [project_id]
        if reason is not None:
            sql += " AND g.reason = ?"
            params.append(reason)
        sql += " ORDER BY g.id"
        return [self._map(r) for r in self._all(sql, params)]

    def counts(self, project_id: int) -> Counts:
        rows = self._all(
            "SELECT kind, COUNT(*) AS n FROM edges WHERE project_id = ? GROUP BY kind",
            (project_id,),
        )
        return Counts({r["kind"]: r["n"] for r in rows})


# -- dependencies ---------------------------------------------------------------


class SqliteDependencies(_Repo):
    def replace_all(self, project_id: int, deps: Sequence[DependencyInput]) -> None:
        """Replace every dependency of the project (resolution is whole-project)."""
        ids = {
            r["path"]: r["id"]
            for r in self._all(
                "SELECT path, id FROM source_files WHERE project_id = ?", (project_id,)
            )
        }
        rows: list[tuple[Any, ...]] = []
        for d in deps:
            if d.source_path not in ids:
                raise StoreError(f"Dependency source {d.source_path!r} is not a file")
            if d.target_path is not None and d.target_path not in ids:
                raise StoreError(f"Dependency target {d.target_path!r} is not a file")
            rows.append(
                (
                    project_id,
                    ids[d.source_path],
                    d.target,
                    d.kind,
                    ids[d.target_path] if d.target_path is not None else None,
                    d.line,
                    d.resolution,
                )
            )
        self._conn.execute(
            "DELETE FROM dependencies WHERE project_id = ?", (project_id,)
        )
        try:
            self._conn.executemany(
                "INSERT INTO dependencies (project_id, source_file_id, target, kind, "
                "target_file_id, line, resolution) VALUES (?, ?, ?, ?, ?, ?, ?)",
                rows,
            )
        except sqlite3.IntegrityError as exc:
            raise StoreError(f"Cannot store dependencies: {exc}") from exc

    def for_project(self, project_id: int) -> list[DependencyRow]:
        rows = self._all(
            "SELECT s.path AS source_path, d.target, d.kind, t.path AS target_path, "
            "d.line, d.resolution FROM dependencies d "
            "JOIN source_files s ON s.id = d.source_file_id "
            "LEFT JOIN source_files t ON t.id = d.target_file_id "
            "WHERE d.project_id = ? ORDER BY s.path, d.line, d.id",
            (project_id,),
        )
        return [
            DependencyRow(
                r["source_path"],
                r["target"],
                r["kind"],
                r["target_path"],
                r["line"],
                r["resolution"],
            )
            for r in rows
        ]


# -- index generation -----------------------------------------------------------


class SqliteGraphState(_Repo):
    """A counter that every committed index bumps, so exports know they are old."""

    def generation(self, project_id: int) -> int:
        row = self._one(
            "SELECT generation FROM graph_state WHERE project_id = ?", (project_id,)
        )
        return int(row["generation"]) if row else 0

    def bump(self, project_id: int) -> int:
        self._conn.execute(
            "INSERT INTO graph_state (project_id, generation, status) "
            "VALUES (?, 1, 'dirty') ON CONFLICT (project_id) DO UPDATE SET "
            "generation = generation + 1, status = 'dirty'",
            (project_id,),
        )
        return self.generation(project_id)


# -- data stores ----------------------------------------------------------------


class SqliteDataStores(_Repo):
    def for_project(self, project_id: int) -> list[DataStoreRef]:
        rows = self._all(
            "SELECT kind, name, qualifier FROM data_stores WHERE project_id = ? "
            "ORDER BY kind, name, qualifier",
            (project_id,),
        )
        return [DataStoreRef(r["kind"], r["name"], r["qualifier"]) for r in rows]


# -- tasks ----------------------------------------------------------------------


class SqliteTasks(_Repo):
    _COLS = (
        "id, project_id, title, kind, target_node_id, scope_json, status, priority, "
        "plan_json, created_by_run, branch, result_json, created_at, updated_at"
    )

    @staticmethod
    def _map(r: sqlite3.Row) -> Task:
        return Task(
            r["id"],
            r["project_id"],
            r["title"],
            r["kind"],
            r["target_node_id"],
            json.loads(r["scope_json"]),
            TaskStatus(r["status"]),
            r["priority"],
            json.loads(r["plan_json"]),
            r["created_by_run"],
            r["branch"],
            json.loads(r["result_json"]) if r["result_json"] is not None else None,
            r["created_at"],
            r["updated_at"],
        )

    def create(
        self,
        project_id: int,
        title: str,
        kind: str,
        *,
        target_node_id: str | None = None,
        scope: Mapping[str, Any] | None = None,
        plan: Mapping[str, Any] | None = None,
        priority: int = 0,
        created_by_run: int | None = None,
        branch: str | None = None,
        status: TaskStatus = TaskStatus.PROPOSED,
    ) -> Task:
        now = self._clock()
        try:
            cur = self._conn.execute(
                "INSERT INTO mod_tasks (project_id, title, kind, target_node_id, "
                "scope_json, "
                "status, priority, plan_json, created_by_run, branch, created_at, "
                "updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    project_id,
                    title,
                    kind,
                    target_node_id,
                    _dumps(dict(scope or {})),
                    status.value,
                    priority,
                    _dumps(dict(plan or {})),
                    created_by_run,
                    branch,
                    now,
                    now,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise StoreError(f"Cannot create task: {exc}") from exc
        task = self.get(int(cur.lastrowid or 0))
        assert task is not None
        return task

    def get(self, task_id: int) -> Task | None:
        row = self._one(f"SELECT {self._COLS} FROM mod_tasks WHERE id = ?", (task_id,))
        return self._map(row) if row else None

    def for_project(
        self, project_id: int, status: TaskStatus | None = None
    ) -> list[Task]:
        sql = f"SELECT {self._COLS} FROM mod_tasks WHERE project_id = ?"
        params: list[Any] = [project_id]
        if status is not None:
            sql += " AND status = ?"
            params.append(status.value)
        sql += " ORDER BY priority DESC, id"
        return [self._map(r) for r in self._all(sql, params)]

    def add_dependency(self, task_id: int, depends_on_id: int) -> None:
        try:
            self._conn.execute(
                # Not OR IGNORE: that would also swallow the CHECK that forbids a
                # task depending on itself. Only a duplicate pair is ignored.
                "INSERT INTO task_deps (task_id, depends_on_id) VALUES (?, ?) "
                "ON CONFLICT (task_id, depends_on_id) DO NOTHING",
                (task_id, depends_on_id),
            )
        except sqlite3.IntegrityError as exc:
            raise StoreError(
                f"Cannot add dependency {task_id} -> {depends_on_id}: {exc}"
            ) from exc

    def dependencies(self, task_id: int) -> list[int]:
        rows = self._all(
            "SELECT depends_on_id FROM task_deps WHERE task_id = ? ORDER BY "
            "depends_on_id",
            (task_id,),
        )
        return [r["depends_on_id"] for r in rows]

    def dependents(self, task_id: int) -> list[int]:
        rows = self._all(
            "SELECT task_id FROM task_deps WHERE depends_on_id = ? ORDER BY task_id",
            (task_id,),
        )
        return [r["task_id"] for r in rows]


# -- agent runs -----------------------------------------------------------------


class SqliteRuns(_Repo):
    _COLS = (
        "id, project_id, agent, persona, lens, parent_run_id, task_id, contract, "
        "input_json, output_json, status, error, started_at, finished_at, "
        "agent_started_at"
    )

    @staticmethod
    def _map(r: sqlite3.Row) -> AgentRun:
        return AgentRun(
            r["id"],
            r["project_id"],
            r["agent"],
            r["persona"],
            r["lens"],
            r["parent_run_id"],
            r["task_id"],
            r["contract"],
            json.loads(r["input_json"]),
            json.loads(r["output_json"]) if r["output_json"] is not None else None,
            r["status"],
            r["error"],
            r["started_at"],
            r["finished_at"],
            r["agent_started_at"],
        )

    def start(
        self,
        project_id: int,
        agent: str,
        contract: str,
        input: Any,
        *,
        parent_run_id: int | None = None,
        task_id: int | None = None,
        persona: str | None = None,
        lens: str | None = None,
    ) -> AgentRun:
        try:
            cur = self._conn.execute(
                "INSERT INTO agent_runs (project_id, agent, persona, lens, "
                "parent_run_id, "
                "task_id, contract, input_json, status, started_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'started', ?)",
                (
                    project_id,
                    agent,
                    persona,
                    lens,
                    parent_run_id,
                    task_id,
                    contract,
                    _dumps(input),
                    self._clock(),
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise StoreError(f"Cannot start run: {exc}") from exc
        run = self.get(int(cur.lastrowid or 0))
        assert run is not None
        return run

    def agent_started(self, run_id: int) -> None:
        """The agent starts now (started_at is when the run was queued)."""
        cur = self._conn.execute(
            "UPDATE agent_runs SET agent_started_at = ? "
            "WHERE id = ? AND status = 'started'",
            (self._clock(), run_id),
        )
        if cur.rowcount != 1:
            raise StoreError(f"No started run {run_id}")

    def finish(
        self,
        run_id: int,
        status: RunStatus,
        output: Any | None = None,
        error: str | None = None,
    ) -> AgentRun:
        if status == "started":
            raise StoreError("A run is finished with succeeded, failed or rejected")
        current = self.get(run_id)
        if current is None:
            raise StoreError(f"No run {run_id}")
        if current.status != "started":
            raise StoreError(f"Run {run_id} is already {current.status}")
        self._conn.execute(
            "UPDATE agent_runs SET status = ?, output_json = ?, error = ?, finished_at "
            "= ? "
            "WHERE id = ?",
            (
                status,
                _dumps(output) if output is not None else None,
                error,
                self._clock(),
                run_id,
            ),
        )
        done = self.get(run_id)
        assert done is not None
        return done

    def get(self, run_id: int) -> AgentRun | None:
        row = self._one(f"SELECT {self._COLS} FROM agent_runs WHERE id = ?", (run_id,))
        return self._map(row) if row else None

    def children(self, run_id: int) -> list[AgentRun]:
        rows = self._all(
            f"SELECT {self._COLS} FROM agent_runs WHERE parent_run_id = ? ORDER BY id",
            (run_id,),
        )
        return [self._map(r) for r in rows]

    def ancestors(self, run_id: int) -> list[AgentRun]:
        """Parent, grandparent, ... root. Stops on a cycle, which cannot be created
        through `start` but could be written by hand."""
        chain: list[AgentRun] = []
        seen = {run_id}
        current = self.get(run_id)
        while current is not None and current.parent_run_id is not None:
            if current.parent_run_id in seen:
                break
            seen.add(current.parent_run_id)
            current = self.get(current.parent_run_id)
            if current is not None:
                chain.append(current)
        return chain

    def for_project(
        self, project_id: int, agent: str | None = None, status: RunStatus | None = None
    ) -> list[AgentRun]:
        sql = f"SELECT {self._COLS} FROM agent_runs WHERE project_id = ?"
        params: list[Any] = [project_id]
        if agent is not None:
            sql += " AND agent = ?"
            params.append(agent)
        if status is not None:
            sql += " AND status = ?"
            params.append(status)
        sql += " ORDER BY id"
        return [self._map(r) for r in self._all(sql, params)]


# -- decisions ------------------------------------------------------------------


class SqliteDecisions(_Repo):
    _COLS = "id, project_id, task_id, run_id, kind, body, author, created_at"

    @staticmethod
    def _map(r: sqlite3.Row) -> Decision:
        return Decision(
            r["id"],
            r["project_id"],
            r["task_id"],
            r["run_id"],
            r["kind"],
            r["body"],
            r["author"],
            r["created_at"],
        )

    def add(
        self,
        project_id: int,
        kind: DecisionKind,
        body: str,
        *,
        author: str = "",
        task_id: int | None = None,
        run_id: int | None = None,
    ) -> Decision:
        try:
            cur = self._conn.execute(
                "INSERT INTO decisions (project_id, task_id, run_id, kind, body, "
                "author, "
                "created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (project_id, task_id, run_id, kind, body, author, self._clock()),
            )
        except sqlite3.IntegrityError as exc:
            raise StoreError(f"Cannot record decision: {exc}") from exc
        row = self._one(
            f"SELECT {self._COLS} FROM decisions WHERE id = ?", (cur.lastrowid,)
        )
        assert row is not None
        return self._map(row)

    def for_project(
        self,
        project_id: int,
        kind: DecisionKind | None = None,
        task_id: int | None = None,
    ) -> list[Decision]:
        sql = f"SELECT {self._COLS} FROM decisions WHERE project_id = ?"
        params: list[Any] = [project_id]
        if kind is not None:
            sql += " AND kind = ?"
            params.append(kind)
        if task_id is not None:
            sql += " AND task_id = ?"
            params.append(task_id)
        sql += " ORDER BY id"
        return [self._map(r) for r in self._all(sql, params)]


# -- specs, reviews and run costs (migrations 0006, 0007) ---------------------


class SqliteSpecs(_Repo):
    """Specs as Analyst runs wrote them, their reviews, and run costs.

    Every write is idempotent by run id: a workflow step that runs again after
    a crash finds what it already saved and never adds a second attempt.
    """

    _SPEC_COLS = (
        "id, project_id, module_path, source_sha256, attempt, status, run_id, "
        "contract, body_json, created_at"
    )
    _REVIEW_COLS = "id, spec_id, run_id, verdict, contract, findings_json, created_at"
    _COST_COLS = (
        "id, project_id, run_id, stage, module_path, agent, model, input_tokens, "
        "output_tokens, cost_usd, recorded_at"
    )

    @staticmethod
    def _spec(r: sqlite3.Row) -> SpecRow:
        return SpecRow(
            r["id"],
            r["project_id"],
            r["module_path"],
            r["source_sha256"],
            r["attempt"],
            r["status"],
            r["run_id"],
            r["contract"],
            json.loads(r["body_json"]),
            r["created_at"],
        )

    @staticmethod
    def _review(r: sqlite3.Row) -> ReviewRow:
        return ReviewRow(
            r["id"],
            r["spec_id"],
            r["run_id"],
            r["verdict"],
            r["contract"],
            json.loads(r["findings_json"]),
            r["created_at"],
        )

    @staticmethod
    def _cost(r: sqlite3.Row) -> CostRow:
        return CostRow(
            r["id"],
            r["project_id"],
            r["run_id"],
            r["stage"],
            r["module_path"],
            r["agent"],
            r["model"],
            r["input_tokens"],
            r["output_tokens"],
            r["cost_usd"],
            r["recorded_at"],
        )

    def save(
        self,
        project_id: int,
        module_path: str,
        source_sha256: str,
        run_id: int,
        contract: str,
        body: Any,
        rules: Sequence[RuleInput],
    ) -> SpecRow:
        """Store the spec written by *run_id*, with its rules and citations, as
        the next attempt for this module and source. Saving the same run again
        returns the row saved the first time."""
        existing = self.by_run(run_id)
        if existing is not None:
            return existing
        row = self._one(
            "SELECT COALESCE(MAX(attempt), 0) + 1 AS next FROM specs "
            "WHERE project_id = ? AND module_path = ? AND source_sha256 = ?",
            (project_id, module_path, source_sha256),
        )
        attempt = int(row["next"]) if row else 1
        try:
            cur = self._conn.execute(
                "INSERT INTO specs (project_id, module_path, source_sha256, attempt, "
                "status, run_id, contract, body_json, created_at) "
                "VALUES (?, ?, ?, ?, 'draft', ?, ?, ?, ?)",
                (
                    project_id,
                    module_path,
                    source_sha256,
                    attempt,
                    run_id,
                    contract,
                    _dumps(body),
                    self._clock(),
                ),
            )
            spec_id = int(cur.lastrowid or 0)
            for position, rule in enumerate(rules, 1):
                rc = self._conn.execute(
                    "INSERT INTO spec_rules (spec_id, rule_key, position, title, "
                    "statement, confidence) VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        spec_id,
                        rule.rule_key,
                        position,
                        rule.title,
                        rule.statement,
                        rule.confidence,
                    ),
                )
                self._conn.executemany(
                    "INSERT INTO rule_citations (rule_id, path, start_line, end_line, "
                    "file_sha256) VALUES (?, ?, ?, ?, ?)",
                    [
                        (rc.lastrowid, c.path, c.start_line, c.end_line, c.file_sha256)
                        for c in rule.citations
                    ],
                )
        except sqlite3.IntegrityError as exc:
            raise StoreError(f"Cannot save the spec of run {run_id}: {exc}") from exc
        saved = self.get(spec_id)
        assert saved is not None
        return saved

    def get(self, spec_id: int) -> SpecRow | None:
        row = self._one(f"SELECT {self._SPEC_COLS} FROM specs WHERE id = ?", (spec_id,))
        return self._spec(row) if row else None

    def by_run(self, run_id: int) -> SpecRow | None:
        row = self._one(
            f"SELECT {self._SPEC_COLS} FROM specs WHERE run_id = ?", (run_id,)
        )
        return self._spec(row) if row else None

    def for_module(self, project_id: int, module_path: str) -> list[SpecRow]:
        rows = self._all(
            f"SELECT {self._SPEC_COLS} FROM specs WHERE project_id = ? AND "
            "module_path = ? ORDER BY id",
            (project_id, module_path),
        )
        return [self._spec(r) for r in rows]

    def for_project(
        self, project_id: int, status: SpecStatus | None = None
    ) -> list[SpecRow]:
        sql = f"SELECT {self._SPEC_COLS} FROM specs WHERE project_id = ?"
        params: list[Any] = [project_id]
        if status is not None:
            sql += " AND status = ?"
            params.append(status)
        return [self._spec(r) for r in self._all(sql + " ORDER BY id", params)]

    def set_status(self, spec_id: int, status: SpecStatus) -> None:
        try:
            cur = self._conn.execute(
                "UPDATE specs SET status = ? WHERE id = ?", (status, spec_id)
            )
        except sqlite3.IntegrityError as exc:
            raise StoreError(f"Cannot set spec {spec_id} to {status}: {exc}") from exc
        if cur.rowcount != 1:
            raise StoreError(f"No spec {spec_id}")

    def citations(self, spec_id: int) -> list[CitationInput]:
        rows = self._all(
            "SELECT c.path, c.start_line, c.end_line, c.file_sha256 FROM "
            "rule_citations c JOIN spec_rules r ON r.id = c.rule_id "
            "WHERE r.spec_id = ? ORDER BY r.position, c.id",
            (spec_id,),
        )
        return [
            CitationInput(r["path"], r["start_line"], r["end_line"], r["file_sha256"])
            for r in rows
        ]

    def save_review(
        self,
        spec_id: int,
        run_id: int,
        verdict: str,
        contract: str,
        findings: Any,
    ) -> ReviewRow:
        """Store the review written by *run_id*; saving it again returns the
        first row. The database refuses a review by the spec's own run."""
        existing = self.review_by_run(run_id)
        if existing is not None:
            return existing
        try:
            cur = self._conn.execute(
                "INSERT INTO reviews (spec_id, run_id, verdict, contract, "
                "findings_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (spec_id, run_id, verdict, contract, _dumps(findings), self._clock()),
            )
        except sqlite3.IntegrityError as exc:
            raise StoreError(f"Cannot save the review of run {run_id}: {exc}") from exc
        row = self._one(
            f"SELECT {self._REVIEW_COLS} FROM reviews WHERE id = ?", (cur.lastrowid,)
        )
        assert row is not None
        return self._review(row)

    def review_by_run(self, run_id: int) -> ReviewRow | None:
        row = self._one(
            f"SELECT {self._REVIEW_COLS} FROM reviews WHERE run_id = ?", (run_id,)
        )
        return self._review(row) if row else None

    def reviews(self, spec_id: int) -> list[ReviewRow]:
        rows = self._all(
            f"SELECT {self._REVIEW_COLS} FROM reviews WHERE spec_id = ? ORDER BY id",
            (spec_id,),
        )
        return [self._review(r) for r in rows]

    def add_cost(
        self,
        project_id: int,
        run_id: int,
        stage: str,
        agent: str,
        *,
        module_path: str | None = None,
        model: str | None = None,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        cost_usd: float | None = None,
    ) -> CostRow:
        """Record a run's usage once; None means not reported (never 0)."""
        row = self._one(
            f"SELECT {self._COST_COLS} FROM run_costs WHERE run_id = ?", (run_id,)
        )
        if row is not None:
            return self._cost(row)
        try:
            cur = self._conn.execute(
                "INSERT INTO run_costs (project_id, run_id, stage, module_path, "
                "agent, model, input_tokens, output_tokens, cost_usd, recorded_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    project_id,
                    run_id,
                    stage,
                    module_path,
                    agent,
                    model,
                    input_tokens,
                    output_tokens,
                    cost_usd,
                    self._clock(),
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise StoreError(f"Cannot record the cost of run {run_id}: {exc}") from exc
        row = self._one(
            f"SELECT {self._COST_COLS} FROM run_costs WHERE id = ?", (cur.lastrowid,)
        )
        assert row is not None
        return self._cost(row)

    def costs(self, project_id: int, run_id: int | None = None) -> list[CostRow]:
        rows = self._all(
            f"SELECT {self._COST_COLS} FROM run_costs WHERE project_id = ? "
            "AND (? IS NULL OR run_id = ?) ORDER BY id",
            (project_id, run_id, run_id),
        )
        return [self._cost(r) for r in rows]


class SqliteMemory(_Repo):
    """Notes a coding agent keeps across sessions (`la_memory_set`), in the
    `agent_memory` table. Values are stored as JSON."""

    def set(self, key: str, value: Any, agent: str = "") -> None:
        self._conn.execute(
            "INSERT INTO agent_memory (key, value, agent, updated_at) "
            "VALUES (?, ?, ?, ?) ON CONFLICT (key) DO UPDATE SET "
            "value = excluded.value, agent = excluded.agent, "
            "updated_at = excluded.updated_at",
            (key, json.dumps(value), agent, self._clock()),
        )

    def get(self, key: str, default: Any = None) -> Any:
        row = self._one("SELECT value FROM agent_memory WHERE key = ?", (key,))
        return default if row is None else json.loads(row["value"])
