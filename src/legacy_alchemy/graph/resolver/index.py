"""Project index: nodes with stable ids, scopes, and the module-name index."""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import PurePosixPath

from legacy_alchemy.graph.resolver.model import Node, ParseStatus, node_id_for
from legacy_alchemy.parsers.base import Entity, ParsedFile, ParsedProject, Span
from legacy_alchemy.parsers.languages.python import module_qualified_name

STDLIB = sys.stdlib_module_names


def parent_dir(path: str) -> str:
    parent = str(PurePosixPath(path).parent)
    return "" if parent == "." else parent


@dataclass(frozen=True)
class FoundModule:
    """Result of looking a dotted module name up on the import roots."""

    paths: tuple[str, ...]  # project files that match: 1 = found, >1 = ambiguous
    package_dir: str | None = None  # directory of the match, when it is a package
    namespace: bool = False  # a directory without __init__.py
    package_over_module: bool = False  # `x/__init__.py` chosen over a same-dir `x.py`


@dataclass
class _RootTable:
    modules: dict[str, str]  # dotted name -> file
    prefixes: set[str]  # proper dotted prefixes of module names (namespace packages)
    shadowed: set[str]  # names where a package hid a same-named module


class ModuleIndex:
    """Dotted module names for the Python files of a project.

    Import roots are the directories absolute imports are relative to:

    - the analysis root (`""`),
    - the parent of every top-level regular package (a directory with an
      `__init__.py` whose own parent has none), which covers `src/` layouts,
    - the importing file's own directory, when that directory is not a package
      (what Python does for a script and its siblings).

    A name found under more than one root, as different files, is ambiguous.
    There is no suffix matching: a name that is not on a root does not resolve.
    """

    def __init__(self, files: dict[str, ParsedFile]) -> None:
        self.paths = sorted(files)
        self.path_set = set(self.paths)
        self.package_dirs = {
            parent_dir(p) for p in self.paths if PurePosixPath(p).name == "__init__.py"
        }
        roots = {""}
        for d in self.package_dirs:
            if d and parent_dir(d) not in self.package_dirs:
                roots.add(parent_dir(d))
        self.roots = sorted(roots)
        self._tables: dict[str, _RootTable] = {}
        self.top_names: set[str] = set()
        for root in self.roots:
            table = self._table(root)
            self.top_names |= {d.split(".")[0] for d in table.modules} | table.prefixes

    def _table(self, root: str) -> _RootTable:
        cached = self._tables.get(root)
        if cached is not None:
            return cached
        modules: dict[str, str] = {}
        shadowed: set[str] = set()
        for p in self.paths:
            rel = (
                p
                if root == ""
                else (p[len(root) + 1 :] if p.startswith(root + "/") else None)
            )
            if rel is None:
                continue
            dotted = module_qualified_name(rel)
            if dotted == "__init__":
                continue
            is_package = PurePosixPath(p).name == "__init__.py"
            if dotted in modules:
                shadowed.add(dotted)
                if is_package:  # a package wins over a module of the same name
                    modules[dotted] = p
            else:
                modules[dotted] = p
        prefixes = {
            ".".join(d.split(".")[:i])
            for d in modules
            for i in range(1, len(d.split(".")))
        }
        table = _RootTable(modules, prefixes, shadowed)
        self._tables[root] = table
        return table

    def roots_for(self, importer: str) -> list[str]:
        roots = list(self.roots)
        own = parent_dir(importer)
        if own not in self.package_dirs and own not in roots:
            roots.append(own)
        return roots

    def find(self, importer: str, dotted: str) -> FoundModule:
        """Look *dotted* up from *importer* (an absolute import)."""
        hits: dict[str, bool] = {}
        namespace_dirs: set[str] = set()
        for root in self.roots_for(importer):
            table = self._table(root)
            path = table.modules.get(dotted)
            if path is not None:
                hits[path] = dotted in table.shadowed
            elif dotted in table.prefixes:
                rel = dotted.replace(".", "/")
                namespace_dirs.add(f"{root}/{rel}" if root else rel)
        if hits:
            paths = tuple(sorted(hits))
            package_dir = None
            if len(paths) == 1 and PurePosixPath(paths[0]).name == "__init__.py":
                package_dir = parent_dir(paths[0])
            return FoundModule(
                paths, package_dir, package_over_module=any(hits.values())
            )
        if namespace_dirs:
            return FoundModule((), sorted(namespace_dirs)[0], namespace=True)
        return FoundModule(())

    def submodule(self, package_dir: str, name: str) -> str | None:
        """File of `package_dir/name/__init__.py` or `package_dir/name.py`."""
        base = f"{package_dir}/{name}" if package_dir else name
        for candidate in (f"{base}/__init__.py", f"{base}.py"):
            if candidate in self.path_set:
                return candidate
        return None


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
        python = {
            p: f for p, f in self.files.items() if f.language == "python" and f.entities
        }
        self.python_files = python
        self.modules = ModuleIndex(python)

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

    def visible_scopes(self, node: Node) -> list[Node]:
        """Scopes whose names are visible from code in *node*, innermost first.

        A class body's names are visible inside the class body only, not inside
        the methods defined in it, so enclosing classes are skipped when walking
        out of a function.
        """
        scopes = [node]
        cur = self.parent(node)
        while cur is not None:
            if cur.kind != "class":
                scopes.append(cur)
            cur = self.parent(cur)
        return scopes

    def enclosing_class(self, node: Node) -> Node | None:
        cur = node if node.kind == "class" else self.parent(node)
        while cur is not None:
            if cur.kind == "class":
                return cur
            cur = self.parent(cur)
        return None

    def named_children(self, scope: Node, name: str) -> list[Node]:
        return self.children.get(scope.node_id, {}).get(name, [])
