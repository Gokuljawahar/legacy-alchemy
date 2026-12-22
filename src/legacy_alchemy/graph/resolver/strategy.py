"""Resolver strategies: one per language with its own binding rules.

`resolve()` builds the index and the language-neutral DEFINES edges, then asks
each strategy for the edges only its language's rules can decide. A language
without a strategy still gets nodes and DEFINES edges.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import ClassVar, Protocol

from legacy_alchemy.core.model import ValueBinding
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


@dataclass(frozen=True)
class VariableValue:
    """What a data item used as a target (CALL WS-PGM, DATASET(WS-FILE)) holds."""

    value: str | None  # set only for [constant-variable]
    reason: str
    candidates: tuple[str, ...] = ()  # literal values it may hold


def variable_value(bindings: Sequence[ValueBinding]) -> VariableValue:
    """The one rule for a target written as a data item, in every language.

    - one binding, the item's initial VALUE, a literal, nothing else writes
      it: that value [constant-variable]. Callers label the edge heuristic: a
      write to a group item containing it is not visible yet.
    - no binding at all: [variable-value-unknown]
    - some write is not a literal: [variable-not-constant]
    - otherwise several literals: [variable-several-values], with candidates
    """
    initial = [b for b in bindings if b.initial]
    if len(bindings) == 1 and len(initial) == 1 and initial[0].value is not None:
        return VariableValue(initial[0].value, "constant-variable")
    if not bindings:
        return VariableValue(None, "variable-value-unknown")
    values = {b.value for b in bindings}
    if None in values:
        return VariableValue(None, "variable-not-constant")
    return VariableValue(
        None,
        "variable-several-values",
        tuple(sorted(v for v in values if v is not None)),
    )
