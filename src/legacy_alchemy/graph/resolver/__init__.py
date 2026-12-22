"""Deterministic resolution of parser output into graph nodes and edges.

`resolve(ParsedProject) -> ResolvedProject` is pure: no relate, no SQLite, no
file access. The builder (T8) persists its result; agents never call it.

Pipeline: index nodes (stable `path::qualified_name` ids) -> DEFINES edges ->
then one strategy per language (`strategy.py`): Python resolves imports,
bases and calls (T5 rules); COBOL PERFORM, CALL and COPY; PowerBuilder
ancestors, events and member calls. Output order follows the input file order,
then source order, so the same input gives byte-identical output.
"""

from __future__ import annotations

from legacy_alchemy.graph.resolver.cobol import CobolStrategy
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
from legacy_alchemy.graph.resolver.powerbuilder import PowerBuilderStrategy
from legacy_alchemy.graph.resolver.python import PythonStrategy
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
    "STRATEGIES",
    "StrategyResult",
    "node_id_for",
    "resolve",
    "weakest",
]


#: Run in this order; Python first keeps its output identical to T5's.
STRATEGIES: tuple[ResolverStrategy, ...] = (
    PythonStrategy(),
    CobolStrategy(),
    PowerBuilderStrategy(),
)


def resolve(
    project: ParsedProject,
    strategies: tuple[ResolverStrategy, ...] = STRATEGIES,
) -> ResolvedProject:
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
        accesses=resolve_accesses(index),
    )
