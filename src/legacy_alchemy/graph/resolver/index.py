"""Project index: nodes with stable ids and scopes."""

from __future__ import annotations

from pathlib import PurePosixPath

from legacy_alchemy.graph.resolver.model import Node, ParseStatus, node_id_for
from legacy_alchemy.parsers.base import Entity, ParsedFile, ParsedProject, Span


class Index:
    """Nodes, scopes and lookups over a parsed project."""

    def __init__(self, project: ParsedProject) -> None:
        self.files: dict[str, ParsedFile] = {f.path: f for f in project.files}
        self.nodes: list[Node] = []
        self.by_id: dict[str, Node] = {}
        self.by_qname: dict[tuple[str, str], list[Node]] = {}
        self.children: dict[str, dict[str, list[Node]]] = {}
        self.module_of: dict[str, Node] = {}
        for f in project.files:
            self._add_file(f)

    # -- construction -------------------------------------------------------

    def _add_file(self, f: ParsedFile) -> None:
        status: ParseStatus = (
            "partial"
            if f.status == "partial"
            else ("parsed" if f.entities else "unparsed")
        )
        entities = f.entities
        if not entities:
            stem = PurePosixPath(f.path).with_suffix("").as_posix().replace("/", ".")
            entities = (
                Entity(
                    kind="module",
                    name=stem.rsplit(".", 1)[-1],
                    qualified_name=stem,
                    span=Span(f.path, 1, f.lines),
                    parent=None,
                ),
            )
        seen: dict[str, int] = {}
        for entity in entities:
            count = seen.get(entity.qualified_name, 0) + 1
            seen[entity.qualified_name] = count
            parent_id = None
            if entity.parent is not None:
                parent = self.node_at(f.path, entity.parent, entity.span.start_line)
                parent_id = parent.node_id if parent is not None else None
            node = Node(
                node_id_for(f.path, entity.qualified_name, count),
                entity,
                parent_id,
                status,
            )
            self.nodes.append(node)
            self.by_id[node.node_id] = node
            self.by_qname.setdefault((f.path, entity.qualified_name), []).append(node)
            if entity.kind == "module":
                self.module_of[f.path] = node
            if parent_id is not None:
                self.children.setdefault(parent_id, {}).setdefault(
                    entity.name, []
                ).append(node)

    # -- lookups ------------------------------------------------------------

    def node_at(self, path: str, qualified_name: str, line: int) -> Node | None:
        """The definition named *qualified_name* whose span contains *line*.

        Several definitions can share a name; the innermost span that contains
        the line wins.
        """
        candidates = self.by_qname.get((path, qualified_name), [])
        containing = [
            n
            for n in candidates
            if n.entity.span.start_line <= line <= n.entity.span.end_line
        ]
        pool = containing or candidates
        if not pool:
            return None
        return min(
            pool, key=lambda n: n.entity.span.end_line - n.entity.span.start_line
        )

    def parent(self, node: Node) -> Node | None:
        return self.by_id.get(node.parent_id) if node.parent_id else None

    def named_children(self, scope: Node, name: str) -> list[Node]:
        return self.children.get(scope.node_id, {}).get(name, [])
