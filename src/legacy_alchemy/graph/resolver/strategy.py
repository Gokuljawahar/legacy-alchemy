"""Resolver strategies: one per language with its own binding rules.

`resolve()` builds the index and the language-neutral DEFINES edges, then asks
each strategy for the edges only its language's rules can decide. A language
without a strategy still gets nodes and DEFINES edges.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar, Protocol

from legacy_alchemy.graph.resolver.index import Index
from legacy_alchemy.graph.resolver.model import (
    Dependency,
    Edge,
    EdgeKind,
    Node,
    Resolution,
)


@dataclass(frozen=True)
class StrategyResult:
    edges: tuple[Edge, ...] = ()
    dependencies: tuple[Dependency, ...] = ()


class ResolverStrategy(Protocol):
    #: languages (parser ids) whose files this strategy resolves
    languages: ClassVar[tuple[str, ...]]

    def resolve(self, index: Index) -> StrategyResult:
        """Edges and dependencies for this strategy's files. Pure."""
        ...


def files_of(index: Index, strategy: ResolverStrategy) -> list[str]:
    """Paths of parsed files in *strategy*'s languages, in input order."""
    return [
        path
        for path, f in index.files.items()
        if f.language in strategy.languages and f.entities
    ]


def caller_node(index: Index, path: str, qualified_name: str, line: int) -> Node:
    return index.node_at(path, qualified_name, line) or index.module_of[path]


def ancestor_of_kind(index: Index, node: Node, kinds: frozenset[str]) -> Node | None:
    cur: Node | None = node
    while cur is not None:
        if cur.kind in kinds:
            return cur
        cur = index.parent(cur)
    return None


def edge(
    kind: EdgeKind,
    src: Node,
    text: str,
    line: int,
    dst: Node | None,
    label: Resolution,
    reason: str,
    candidates: tuple[str, ...] = (),
) -> Edge:
    """An edge; *dst* None means unresolved whatever *label* says."""
    if dst is None:
        return Edge(
            kind, src.node_id, None, text, line, "unresolved", reason, candidates
        )
    return Edge(kind, src.node_id, dst.node_id, text, line, label, reason, candidates)
