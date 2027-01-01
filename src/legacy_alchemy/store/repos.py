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
    CitationInput,
    CostRow,
    Decision,
    DecisionKind,
    Project,
    ReviewRow,
    RuleInput,
    RunStatus,
    SpecRow,
    SpecStatus,
    StoreError,
    Task,
    TaskStatus,
)

Clock = Callable[[], str]


def _dumps(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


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
        "agent_started_at, graph_generation"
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
            r["graph_generation"],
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
        graph_generation: int = 0,
    ) -> AgentRun:
        try:
            cur = self._conn.execute(
                "INSERT INTO agent_runs (project_id, agent, persona, lens, "
                "parent_run_id, task_id, contract, input_json, status, started_at, "
                "graph_generation) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'started', ?, ?)",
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
                    graph_generation,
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
        "contract, body_json, created_at, graph_generation"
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
            r["graph_generation"],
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
        run = self._one(
            "SELECT graph_generation FROM agent_runs WHERE id = ?", (run_id,)
        )
        graph_generation = int(run["graph_generation"]) if run is not None else 0
        try:
            cur = self._conn.execute(
                "INSERT INTO specs (project_id, module_path, source_sha256, attempt, "
                "status, run_id, contract, body_json, created_at, graph_generation) "
                "VALUES (?, ?, ?, ?, 'draft', ?, ?, ?, ?, ?)",
                (
                    project_id,
                    module_path,
                    source_sha256,
                    attempt,
                    run_id,
                    contract,
                    _dumps(body),
                    self._clock(),
                    graph_generation,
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
