"""Plain records the store returns and accepts. No SQL here, no engine types."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Literal

#: Open since schema v4: "module", "class", "function", "method" for Python;
#: "program", "section", "paragraph", "object", "control", "event" ... for
#: legacy languages (core.model.KNOWN_UNIT_KINDS). Only "" is refused.
EntityKind = str
EdgeKind = Literal["DEFINES", "IMPORTS", "INHERITS", "CALLS", "INCLUDES", "ACCESSES"]
#: What an ACCESSES edge does to its data store.
DataOp = Literal["read", "write", "update", "delete", "access"]
Resolution = Literal["exact", "heuristic", "unresolved"]
ParseStatus = Literal["parsed", "partial", "unparsed"]
DecisionKind = Literal["decision", "note", "risk", "assumption"]
DependencyKind = Literal["internal", "stdlib", "third_party", "unresolved"]
RunStatus = Literal["started", "succeeded", "failed", "rejected"]


class StoreError(Exception):
    """A request the store cannot honour (unknown id, invalid reference)."""


class TaskStatus(StrEnum):
    PROPOSED = "proposed"
    APPROVED = "approved"
    REJECTED = "rejected"
    IN_PROGRESS = "in_progress"
    VERIFYING = "verifying"
    DONE = "done"
    FAILED = "failed"
    BLOCKED = "blocked"


@dataclass(frozen=True)
class Project:
    id: int
    name: str
    root_path: str
    source_root: str
    created_at: str


@dataclass(frozen=True)
class FileInput:
    path: str
    language: str
    sha256: str
    lines: int = 0
    size_bytes: int = 0
    parser: str | None = None
    parser_version: str | None = None
    parse_status: ParseStatus = "parsed"
    diagnostics: tuple[dict[str, Any], ...] = ()
    #: the parser's output (`ParsedFile.to_dict()`), kept so an unchanged file
    #: is not parsed again; None = do not cache
    facts: dict[str, Any] | None = None


@dataclass(frozen=True)
class CachedFacts:
    """What a file looked like when its facts were cached."""

    sha256: str
    parser_version: str | None
    facts: dict[str, Any]


@dataclass(frozen=True)
class SourceFile:
    id: int
    project_id: int
    path: str
    language: str
    sha256: str
    lines: int
    size_bytes: int
    parser: str | None
    parser_version: str | None
    parse_status: ParseStatus
    diagnostics: tuple[dict[str, Any], ...]
    parsed_at: str | None


@dataclass(frozen=True, order=True)
class DataStoreRef:
    """A data store by identity: a table, file, queue, screen, DataWindow ...

    `qualifier` is the SQL schema (`PROD` in `PROD.ACCOUNT`), "" if none.
    Instances sort by kind, then name, then qualifier.
    """

    kind: str
    name: str
    qualifier: str = ""


@dataclass(frozen=True)
class EntityInput:
    node_id: str
    kind: EntityKind
    name: str
    qualified_name: str
    start_line: int
    end_line: int
    parent_node_id: str | None = None
    signature: str | None = None
    docstring: str | None = None
    decorators: tuple[str, ...] = ()
    spelling: str | None = None  # name as written, when `name` is case-folded


@dataclass(frozen=True)
class EntityRow:
    id: int
    project_id: int
    file_id: int
    path: str
    node_id: str
    kind: EntityKind
    name: str
    qualified_name: str
    parent_id: int | None
    start_line: int
    end_line: int
    signature: str | None
    docstring: str | None
    decorators: tuple[str, ...]
    spelling: str | None = None


@dataclass(frozen=True)
class EdgeInput:
    kind: EdgeKind
    src_node_id: str
    dst_node_id: str | None
    dst_ref: str
    line: int
    resolution: Resolution
    reason: str
    candidates: tuple[str, ...] = ()
    #: ACCESSES only: the store used (None when unresolved) and the operation
    dst_store: DataStoreRef | None = None
    op: DataOp | None = None


@dataclass(frozen=True)
class EdgeRow:
    id: int
    project_id: int
    kind: EdgeKind
    src_node_id: str
    dst_node_id: str | None
    dst_ref: str
    line: int
    resolution: Resolution
    reason: str
    candidates: tuple[str, ...]
    dst_store: DataStoreRef | None = None
    op: DataOp | None = None


@dataclass(frozen=True)
class DependencyInput:
    """A file's dependency on a module (the resolver's `Dependency`)."""

    source_path: str
    target: str  # module name for internal, top-level package otherwise
    kind: DependencyKind
    target_path: str | None  # the project file, exactly for "internal"
    line: int
    resolution: Resolution


DependencyRow = DependencyInput


@dataclass(frozen=True)
class Task:
    id: int
    project_id: int
    title: str
    kind: str
    target_node_id: str | None
    scope: dict[str, Any]
    status: TaskStatus
    priority: int
    plan: dict[str, Any]
    created_by_run: int | None
    branch: str | None
    result: dict[str, Any] | None
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class AgentRun:
    id: int
    project_id: int
    agent: str
    persona: str | None
    lens: str | None
    parent_run_id: int | None
    task_id: int | None
    contract: str
    input: Any
    output: Any | None
    status: RunStatus
    error: str | None
    #: when the run was queued
    started_at: str
    finished_at: str | None
    #: when the agent last started for it (None: not yet)
    agent_started_at: str | None = None


@dataclass(frozen=True)
class Decision:
    id: int
    project_id: int
    task_id: int | None
    run_id: int | None
    kind: DecisionKind
    body: str
    author: str
    created_at: str


SpecStatus = Literal["draft", "in_review", "accepted", "approved", "rejected", "stale"]


@dataclass(frozen=True)
class CitationInput:
    path: str
    start_line: int
    end_line: int
    file_sha256: str  # the cited file's hash when the context was issued


@dataclass(frozen=True)
class RuleInput:
    rule_key: str  # BR-<MODULE>-NNN
    title: str
    statement: str
    confidence: str
    citations: tuple[CitationInput, ...]


@dataclass(frozen=True)
class SpecRow:
    id: int
    project_id: int
    module_path: str
    source_sha256: str
    attempt: int
    status: SpecStatus
    run_id: int  # the Analyst run that wrote it
    contract: str
    body: Any
    created_at: str


@dataclass(frozen=True)
class ReviewRow:
    id: int
    spec_id: int
    run_id: int  # the Reviewer run
    verdict: str
    contract: str
    findings: Any
    created_at: str


@dataclass(frozen=True)
class CostRow:
    id: int
    project_id: int
    run_id: int | None
    stage: str
    module_path: str | None
    agent: str
    model: str | None
    #: None: not reported, shown as "unknown"
    input_tokens: int | None
    output_tokens: int | None
    cost_usd: float | None
    recorded_at: str


@dataclass(frozen=True)
class Counts:
    """Row counts by kind, for consistency checks against the graph index."""

    by_kind: dict[str, int] = field(default_factory=dict)

    @property
    def total(self) -> int:
        return sum(self.by_kind.values())
