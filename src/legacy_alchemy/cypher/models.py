"""Plain records accepted and returned by the canonical Relate graph."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

EntityKind = str
EdgeKind = Literal["DEFINES", "IMPORTS", "INHERITS", "CALLS", "INCLUDES", "ACCESSES"]
DataOp = Literal["read", "write", "update", "delete", "access"]
Resolution = Literal["exact", "heuristic", "unresolved"]
ParseStatus = Literal["parsed", "partial", "unparsed"]
DependencyKind = Literal["internal", "stdlib", "third_party", "unresolved"]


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
    #: ParsedFile.to_dict(); None means parse again next time.
    facts: dict[str, Any] | None = None


@dataclass(frozen=True)
class CachedFacts:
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
    """A table, file, dataset, queue, screen or other data store."""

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
    spelling: str | None = None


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
    source_path: str
    target: str
    kind: DependencyKind
    target_path: str | None
    line: int
    resolution: Resolution


DependencyRow = DependencyInput
