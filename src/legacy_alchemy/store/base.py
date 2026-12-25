"""Repository interfaces. A second SQL engine implements these, nothing else changes.

Application code depends on these protocols and on `store.models`, never on
`sqlite3`. Writes made through a store belong to its current transaction: they
become durable when the store is committed (leaving a `with` block commits).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from contextlib import AbstractContextManager
from types import TracebackType
from typing import Any, Protocol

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
    Task,
    TaskStatus,
)


class ProjectRepo(Protocol):
    def create(self, name: str, root_path: str, source_root: str = "") -> Project: ...
    def get(self, project_id: int) -> Project | None: ...
    def get_by_root(self, root_path: str) -> Project | None: ...
    def ensure(self, name: str, root_path: str, source_root: str = "") -> Project: ...


class FileRepo(Protocol):
    def upsert(self, project_id: int, file: FileInput) -> SourceFile: ...
    def get(self, project_id: int, path: str) -> SourceFile | None: ...
    def for_project(self, project_id: int) -> list[SourceFile]: ...
    def delete(self, project_id: int, path: str) -> bool: ...
    def hashes(self, project_id: int) -> dict[str, str]: ...
    def cached_facts(self, project_id: int) -> dict[str, CachedFacts]: ...
    def partial(self, project_id: int) -> list[SourceFile]: ...


class EntityRepo(Protocol):
    def replace_for_file(
        self, project_id: int, file_id: int, entities: Sequence[EntityInput]
    ) -> None: ...
    def get_by_node_id(self, project_id: int, node_id: str) -> EntityRow | None: ...
    def list_for_file(self, file_id: int) -> list[EntityRow]: ...
    def find(
        self,
        project_id: int,
        text: str,
        kinds: Sequence[EntityKind] = (),
        limit: int = 20,
    ) -> list[EntityRow]: ...
    def counts(self, project_id: int) -> Counts: ...


class EdgeRepo(Protocol):
    def replace_all(self, project_id: int, edges: Sequence[EdgeInput]) -> None: ...
    def outgoing(
        self, project_id: int, node_id: str, kind: EdgeKind | None = None
    ) -> list[EdgeRow]: ...
    def incoming(
        self, project_id: int, node_id: str, kind: EdgeKind | None = None
    ) -> list[EdgeRow]: ...
    def for_project(
        self, project_id: int, kinds: Sequence[EdgeKind] = ()
    ) -> list[EdgeRow]: ...
    def accessing(self, project_id: int, store: DataStoreRef) -> list[EdgeRow]: ...
    def unresolved(
        self, project_id: int, reason: str | None = None
    ) -> list[EdgeRow]: ...
    def counts(self, project_id: int) -> Counts: ...


class DependencyRepo(Protocol):
    def replace_all(self, project_id: int, deps: Sequence[DependencyInput]) -> None: ...
    def for_project(self, project_id: int) -> list[DependencyRow]: ...


class GraphStateRepo(Protocol):
    def generation(self, project_id: int) -> int: ...
    def bump(self, project_id: int) -> int: ...


class DataStoreRepo(Protocol):
    def for_project(self, project_id: int) -> list[DataStoreRef]: ...


class TaskRepo(Protocol):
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
    ) -> Task: ...
    def get(self, task_id: int) -> Task | None: ...
    def for_project(
        self, project_id: int, status: TaskStatus | None = None
    ) -> list[Task]: ...
    def add_dependency(self, task_id: int, depends_on_id: int) -> None: ...
    def dependencies(self, task_id: int) -> list[int]: ...
    def dependents(self, task_id: int) -> list[int]: ...


class RunRepo(Protocol):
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
    ) -> AgentRun: ...
    def agent_started(self, run_id: int) -> None: ...
    def finish(
        self,
        run_id: int,
        status: RunStatus,
        output: Any | None = None,
        error: str | None = None,
    ) -> AgentRun: ...
    def get(self, run_id: int) -> AgentRun | None: ...
    def children(self, run_id: int) -> list[AgentRun]: ...
    def ancestors(self, run_id: int) -> list[AgentRun]: ...
    def for_project(
        self, project_id: int, agent: str | None = None, status: RunStatus | None = None
    ) -> list[AgentRun]: ...


class DecisionRepo(Protocol):
    def add(
        self,
        project_id: int,
        kind: DecisionKind,
        body: str,
        *,
        author: str = "",
        task_id: int | None = None,
        run_id: int | None = None,
    ) -> Decision: ...
    def for_project(
        self,
        project_id: int,
        kind: DecisionKind | None = None,
        task_id: int | None = None,
    ) -> list[Decision]: ...


class SpecRepo(Protocol):
    def save(
        self,
        project_id: int,
        module_path: str,
        source_sha256: str,
        run_id: int,
        contract: str,
        body: Any,
        rules: Sequence[RuleInput],
    ) -> SpecRow: ...
    def get(self, spec_id: int) -> SpecRow | None: ...
    def by_run(self, run_id: int) -> SpecRow | None: ...
    def for_module(self, project_id: int, module_path: str) -> list[SpecRow]: ...
    def for_project(
        self, project_id: int, status: SpecStatus | None = None
    ) -> list[SpecRow]: ...
    def set_status(self, spec_id: int, status: SpecStatus) -> None: ...
    def citations(self, spec_id: int) -> list[CitationInput]: ...
    def save_review(
        self, spec_id: int, run_id: int, verdict: str, contract: str, findings: Any
    ) -> ReviewRow: ...
    def review_by_run(self, run_id: int) -> ReviewRow | None: ...
    def reviews(self, spec_id: int) -> list[ReviewRow]: ...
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
    ) -> CostRow: ...
    def costs(self, project_id: int, run_id: int | None = None) -> list[CostRow]: ...


class MemoryRepo(Protocol):
    def set(self, key: str, value: Any, agent: str = "") -> None: ...
    def get(self, key: str, default: Any = None) -> Any: ...


class Store(Protocol):
    """A database session: repositories plus transaction control."""

    # Read-only properties, so an implementation may narrow each repository type.
    @property
    def projects(self) -> ProjectRepo: ...
    @property
    def files(self) -> FileRepo: ...
    @property
    def entities(self) -> EntityRepo: ...
    @property
    def edges(self) -> EdgeRepo: ...
    @property
    def data_stores(self) -> DataStoreRepo: ...
    @property
    def dependencies(self) -> DependencyRepo: ...
    @property
    def graph_state(self) -> GraphStateRepo: ...
    @property
    def tasks(self) -> TaskRepo: ...
    @property
    def runs(self) -> RunRepo: ...
    @property
    def decisions(self) -> DecisionRepo: ...
    @property
    def specs(self) -> SpecRepo: ...
    @property
    def memory(self) -> MemoryRepo: ...

    def __enter__(self) -> Store: ...
    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None: ...
    def commit(self) -> None: ...
    def rollback(self) -> None: ...
    def begin_write(self) -> None: ...
    def close(self) -> None: ...
    def transaction(self) -> AbstractContextManager[None]: ...


__all__ = [
    "DataStoreRepo",
    "DecisionRepo",
    "SpecRepo",
    "DependencyRepo",
    "GraphStateRepo",
    "EdgeRepo",
    "EntityRepo",
    "FileRepo",
    "ProjectRepo",
    "RunRepo",
    "Store",
    "TaskRepo",
]
