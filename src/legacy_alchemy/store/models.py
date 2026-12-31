"""Plain records the store returns and accepts. No SQL here, no engine types."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Literal

DecisionKind = Literal["decision", "note", "risk", "assumption"]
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
    #: immutable Relate graph generation used to build this run's context
    graph_generation: int = 0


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
    #: immutable Relate graph generation used by the Analyst run
    graph_generation: int = 0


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
