"""Resolver output: graph nodes, edges and dependencies.

Every edge carries a `resolution` label and a short `reason` code. The labels
mean:

- `exact`: the language's own rules determine the target (Python name
  binding, COBOL PERFORM scope, PowerBuilder ancestor lookup). The same
  source always means the same target, whatever is true at run time.
- `heuristic`: a likely target, chosen by a stated rule that can be wrong
  (unique name in the project, approximate MRO, a local module that shadows the
  standard library, a star import). Consumers must not present these as fact.
- `unresolved`: no target, either because none exists in the project (external
  library, builtin, dynamic call) or because the resolver refuses to guess
  (several candidates). `candidates` lists them when there are some.

Reason codes are documented in `design.md` and asserted in the resolver tests.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from legacy_alchemy.parsers.base import Diagnostic, Entity

if TYPE_CHECKING:
    from legacy_alchemy.graph.resolver.data import Access

Resolution = Literal["exact", "heuristic", "unresolved"]
#: INCLUDES is a textual include (COBOL COPY); the store accepts it from
#: migration 0004 (task 8).
EdgeKind = Literal["DEFINES", "IMPORTS", "INHERITS", "CALLS", "INCLUDES"]
ParseStatus = Literal["parsed", "partial", "unparsed"]
DependencyKind = Literal["internal", "stdlib", "third_party", "unresolved"]

_RANK: dict[str, int] = {"exact": 0, "heuristic": 1, "unresolved": 2}


def weakest(*labels: Resolution) -> Resolution:
    """The least certain of *labels*."""
    worst = max(labels, key=lambda lab: _RANK[lab])
    return worst


def node_id_for(path: str, qualified_name: str, occurrence: int = 1) -> str:
    """`path::qualified_name`, with `#2`, `#3`... for later redefinitions.

    Two definitions with one qualified name in one file (a property and its
    setter, `typing.overload`, `if/else` definitions) are different nodes. The
    first keeps the plain id, so ids stay stable as long as the order of the
    redefinitions does.
    """
    base = f"{path}::{qualified_name}"
    return base if occurrence == 1 else f"{base}#{occurrence}"


@dataclass(frozen=True)
class Node:
    node_id: str
    entity: Entity
    parent_id: str | None
    #: "parsed": fully parsed. "partial": the file had parse errors, so symbols
    #: may be missing (absent does not mean undefined). "unparsed": no parser
    #: exists for the language, so the file has a module node and nothing else.
    parse_status: ParseStatus = "parsed"

    @property
    def path(self) -> str:
        return self.entity.span.path

    @property
    def kind(self) -> str:
        return self.entity.kind

    @property
    def qualified_name(self) -> str:
        return self.entity.qualified_name

    def to_dict(self) -> dict[str, Any]:
        e = self.entity
        return {
            "node_id": self.node_id,
            "kind": e.kind,
            "name": e.name,
            "qualified_name": e.qualified_name,
            "path": self.path,
            "start_line": e.span.start_line,
            "end_line": e.span.end_line,
            "parent_id": self.parent_id,
            "parse_status": self.parse_status,
        }


@dataclass(frozen=True)
class Edge:
    kind: EdgeKind
    src_id: str
    dst_id: str | None
    #: what the source wrote (callee text, module name, base class text); for an
    #: external target, the dotted name with import aliases expanded
    dst_ref: str
    line: int
    resolution: Resolution
    reason: str
    candidates: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if (self.resolution == "unresolved") != (self.dst_id is None):
            raise ValueError(
                f"edge {self.kind} {self.src_id}->{self.dst_ref}: dst_id must be set "
                f"exactly when resolution is not 'unresolved'"
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "src_id": self.src_id,
            "dst_id": self.dst_id,
            "dst_ref": self.dst_ref,
            "line": self.line,
            "resolution": self.resolution,
            "reason": self.reason,
            "candidates": list(self.candidates),
        }


@dataclass(frozen=True)
class Dependency:
    """A file's dependency on a module: another project file or an external package."""

    source_file: str
    target: str  # module qualified name for internal, top-level package otherwise
    kind: DependencyKind
    target_path: str | None  # the project file, for internal dependencies
    line: int
    resolution: Resolution

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_file": self.source_file,
            "target": self.target,
            "kind": self.kind,
            "target_path": self.target_path,
            "line": self.line,
            "resolution": self.resolution,
        }


@dataclass(frozen=True)
class ResolvedProject:
    nodes: tuple[Node, ...]
    edges: tuple[Edge, ...]
    dependencies: tuple[Dependency, ...]
    #: parse diagnostics by file, so partial files can be explained
    diagnostics: Mapping[str, tuple[Diagnostic, ...]]
    #: data accesses (graph.resolver.data.Access); ACCESSES edges in the store
    accesses: tuple[Access, ...] = ()

    def node(self, node_id: str) -> Node:
        for n in self.nodes:
            if n.node_id == node_id:
                return n
        raise KeyError(node_id)

    def to_dict(self) -> dict[str, Any]:
        return {
            "nodes": [n.to_dict() for n in self.nodes],
            "edges": [e.to_dict() for e in self.edges],
            "dependencies": [d.to_dict() for d in self.dependencies],
            "diagnostics": {
                path: [d.to_dict() for d in diags]
                for path, diags in sorted(self.diagnostics.items())
            },
            **(
                {"accesses": [a.to_dict() for a in self.accesses]}
                if self.accesses
                else {}
            ),
        }
