"""Deterministic resolution of parser output into graph nodes and edges.

`resolve(ParsedProject) -> ResolvedProject` is pure: no relate, no SQLite, no
file access. The indexing service persists its result; agents never call it.

Pipeline: index nodes (stable `path::qualified_name` ids) -> DEFINES edges ->
then the resolver of each language (its folder's `resolver.py`, see
`strategy.py`) for the edges only its rules can decide. Output order follows
the input file order, then source order, so the same input gives
byte-identical output.
"""

from __future__ import annotations

from collections.abc import Sequence

from legacy_alchemy.graph.resolver.data import Access, StoreRef, resolve_accesses
from legacy_alchemy.graph.resolver.index import Index
from legacy_alchemy.graph.resolver.model import (
    Dependency,
    Edge,
    EdgeKind,
    Node,
    ParseStatus,
    Resolution,
    ResolvedProject,
    node_id_for,
    weakest,
)
from legacy_alchemy.graph.resolver.strategy import ResolverStrategy, StrategyResult
from legacy_alchemy.parsers.base import ParsedProject

__all__ = [
    "Access",
    "StoreRef",
    "Dependency",
    "Edge",
    "EdgeKind",
    "Node",
    "ParseStatus",
    "Resolution",
    "ResolverStrategy",
    "ResolvedProject",
    "StrategyResult",
    "node_id_for",
    "resolve",
    "weakest",
]


def resolve(
    project: ParsedProject,
    strategies: Sequence[ResolverStrategy] | None = None,
) -> ResolvedProject:
    """Resolve *project* with *strategies*, by default every language's resolver."""
    if strategies is None:
        from legacy_alchemy.parsers.registry import default_registry

        strategies = default_registry().resolvers()
    index = Index(project)
    edges: list[Edge] = []
    # DEFINES: containment, for every node that has a parent
    for node in index.nodes:
        if node.parent_id is not None:
            edges.append(
                Edge(
                    "DEFINES",
                    node.parent_id,
                    node.node_id,
                    node.qualified_name,
                    node.entity.span.start_line,
                    "exact",
                    "containment",
                )
            )
    dependencies: list[Dependency] = []
    for strategy in strategies:
        result = strategy.resolve(index)
        edges.extend(result.edges)
        dependencies.extend(result.dependencies)
    return ResolvedProject(
        nodes=tuple(index.nodes),
        edges=tuple(edges),
        dependencies=tuple(dependencies),
        diagnostics={f.path: f.diagnostics for f in project.files if f.diagnostics},
        accesses=resolve_accesses(index, edges, strategies),
    )
