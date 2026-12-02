"""Deterministic resolution of parser output into graph nodes and edges.

`resolve(ParsedProject) -> ResolvedProject` is pure: no relate, no SQLite, no
file access. The builder (T8) persists its result; agents never call it.

Pipeline: index nodes (stable `path::qualified_name` ids) -> DEFINES edges ->
imports (IMPORTS edges, dependencies, name bindings) -> INHERITS edges -> CALLS
edges. Output order follows the input file order, then source order, so the same
input gives byte-identical output.
"""

from __future__ import annotations

from legacy_alchemy.graph.resolver.calls import NameResolver
from legacy_alchemy.graph.resolver.imports import (
    Context,
    build_bindings,
    process_imports,
)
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
from legacy_alchemy.graph.resolver.targets import (
    Target,
    TExternal,
    TModule,
    TNode,
)
from legacy_alchemy.parsers.base import ParsedProject

__all__ = [
    "Dependency",
    "Edge",
    "EdgeKind",
    "Node",
    "ParseStatus",
    "Resolution",
    "ResolvedProject",
    "node_id_for",
    "resolve",
    "weakest",
]


def _edge_from_target(
    kind: EdgeKind, src: Node, text: str, line: int, t: Target, module_reason: str
) -> Edge:
    """Turn a resolved target into an edge.

    `dst_ref` is the name as written, except for an external target, where it is
    the dotted name with import aliases expanded (`np.zeros` -> `numpy.zeros`).
    """
    if isinstance(t, TNode):
        return Edge(
            kind,
            src.node_id,
            t.node.node_id,
            text,
            line,
            t.label,
            t.reason,
            t.candidates,
        )
    if isinstance(t, TModule):
        return Edge(kind, src.node_id, None, text, line, "unresolved", module_reason)
    if isinstance(t, TExternal):
        return Edge(
            kind, src.node_id, None, t.dotted, line, "unresolved", f"external:{t.kind}"
        )
    return Edge(
        kind, src.node_id, None, text, line, "unresolved", t.reason, t.candidates
    )


def resolve(project: ParsedProject) -> ResolvedProject:
    index = Index(project)
    ctx = Context(index)
    build_bindings(ctx)
    names = NameResolver(ctx)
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

    import_edges, dependencies = process_imports(ctx)
    edges.extend(import_edges)

    for node in index.nodes:
        if node.kind == "class" and node.path in index.python_files:
            scope = index.parent(node) or node
            for text in node.entity.bases:
                t = names.resolve_base(scope, text)
                line = node.entity.span.start_line
                edges.append(
                    _edge_from_target(
                        "INHERITS", node, text, line, t, "base-not-a-class"
                    )
                )

    for path, f in index.python_files.items():
        for call in f.calls:
            caller = (
                index.node_at(path, call.caller, call.line) or index.module_of[path]
            )
            t = names.resolve_expr(caller, call.callee_text)
            edges.append(
                _edge_from_target(
                    "CALLS", caller, call.callee_text, call.line, t, "call-of-module"
                )
            )

    return ResolvedProject(
        nodes=tuple(index.nodes),
        edges=tuple(edges),
        dependencies=tuple(dependencies),
        diagnostics={f.path: f.diagnostics for f in project.files if f.diagnostics},
    )
