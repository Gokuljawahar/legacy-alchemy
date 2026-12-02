"""Import resolution: modules, bindings, IMPORTS edges and dependencies."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import PurePosixPath

from legacy_alchemy.graph.resolver.index import STDLIB, Index, parent_dir
from legacy_alchemy.graph.resolver.model import Dependency, Edge, Node, Resolution
from legacy_alchemy.graph.resolver.targets import (
    Target,
    TExternal,
    TModule,
    TNode,
    TUnresolved,
    chain,
    describe,
)

MAX_REEXPORT_DEPTH = 8


@dataclass(frozen=True)
class PlainImport:
    """`import a.b.c` binds the top-level name `a`."""

    top: str


@dataclass(frozen=True)
class ModuleAlias:
    """`import a.b as c` binds `c` to module `a.b`."""

    dotted: str


@dataclass(frozen=True)
class FromImport:
    """`from module import name` (module may be relative: level > 0)."""

    level: int
    module: str
    name: str


Binding = PlainImport | ModuleAlias | FromImport


@dataclass(frozen=True)
class StarImport:
    level: int
    module: str
    line: int


@dataclass
class Context:
    index: Index
    #: scope node id -> local name -> bindings introduced by imports in that scope
    bindings: dict[str, dict[str, list[Binding]]] = field(default_factory=dict)
    #: module path -> `from m import *` statements at module level
    stars: dict[str, list[StarImport]] = field(default_factory=dict)


# -- modules ------------------------------------------------------------------


def _ref(level: int, dotted: str) -> str:
    return "." * level + dotted


def resolve_module(
    ctx: Context, importer: str, dotted: str, level: int
) -> TModule | TExternal | TUnresolved:
    """Resolve the module named in an import statement written in *importer*."""
    ix = ctx.index
    if level > 0:
        base = parent_dir(importer)
        for _ in range(level - 1):
            if base == "":
                return TUnresolved("relative-beyond-root", _ref(level, dotted))
            base = parent_dir(base)
        label: Resolution = "exact" if base in ix.modules.package_dirs else "heuristic"
        reason = "relative" if label == "exact" else "relative-in-namespace-dir"
        if not dotted:
            init = f"{base}/__init__.py" if base else "__init__.py"
            if init in ix.modules.path_set:
                return TModule(init, base, _ref(level, ""), label, reason)
            return TModule(None, base, _ref(level, ""), label, "namespace-package")
        rel = f"{base}/{dotted.replace('.', '/')}" if base else dotted.replace(".", "/")
        for candidate, pkg in ((f"{rel}/__init__.py", rel), (f"{rel}.py", None)):
            if candidate in ix.modules.path_set:
                return TModule(candidate, pkg, _ref(level, dotted), label, reason)
        if any(p.startswith(rel + "/") for p in ix.modules.paths):
            return TModule(None, rel, _ref(level, dotted), label, "namespace-package")
        return TUnresolved("module-not-found", _ref(level, dotted))

    found = ix.modules.find(importer, dotted)
    top = dotted.split(".")[0]
    if len(found.paths) > 1:
        return TUnresolved("ambiguous-module", dotted, found.paths)
    if found.paths:
        path = found.paths[0]
        if top in STDLIB:
            return TModule(
                path, found.package_dir, dotted, "heuristic", "shadows-stdlib"
            )
        reason = "package-over-module" if found.package_over_module else "module"
        return TModule(path, found.package_dir, dotted, "exact", reason)
    if found.namespace:
        return TModule(None, found.package_dir, dotted, "exact", "namespace-package")
    if top in STDLIB:
        return TExternal(dotted, "stdlib")
    if top in ix.modules.top_names:
        return TUnresolved("module-not-found", dotted)
    return TExternal(dotted, "third_party")


def _module_node(ctx: Context, path: str) -> Node:
    return ctx.index.module_of[path]


# -- names inside modules -----------------------------------------------------


def node_target(nodes: list[Node], reason: str) -> TNode:
    """One definition is exact. Several (redefinition) pick the last, heuristically."""
    if len(nodes) == 1:
        return TNode(nodes[0], "exact", reason)
    return TNode(nodes[-1], "heuristic", f"redefined:{len(nodes)}")


def lookup_in_module(
    ctx: Context,
    mod: TModule,
    name: str,
    seen: frozenset[tuple[str, str]] = frozenset(),
) -> Target:
    """The meaning of `mod.name`: a definition, a re-export, or a submodule."""
    ix = ctx.index
    ref = f"{mod.dotted}.{name}" if mod.dotted else name
    if mod.path is not None:
        key = (mod.path, name)
        if key in seen or len(seen) > MAX_REEXPORT_DEPTH:
            return TUnresolved("import-cycle", ref)
        modnode = _module_node(ctx, mod.path)
        defs = [
            n
            for n in ix.named_children(modnode, name)
            if n.kind in ("function", "class")
        ]
        if defs:
            return chain(mod, node_target(defs, "module-attr"))
        bound = ctx.bindings.get(modnode.node_id, {}).get(name)
        if bound:
            inner = resolve_bindings(ctx, mod.path, name, bound, seen | {key})
            if isinstance(inner, TNode | TModule):
                return chain(mod, _retag(inner, "reexport"))
            return inner
    if mod.package_dir is not None:
        sub = ix.modules.submodule(mod.package_dir, name)
        if sub is not None:
            is_pkg = PurePosixPath(sub).name == "__init__.py"
            sub_dir = parent_dir(sub) if is_pkg else None
            return chain(mod, TModule(sub, sub_dir, ref, "exact", "submodule"))
    if mod.path is not None and _module_node(ctx, mod.path).parse_status == "partial":
        return TUnresolved("partial-module", ref)
    return TUnresolved("name-not-in-module", ref)


def _retag(t: TNode | TModule, reason: str) -> TNode | TModule:
    return replace(t, reason=reason) if t.label == "exact" else t


# -- bindings -----------------------------------------------------------------


def resolve_binding(
    ctx: Context,
    importer: str,
    binding: Binding,
    seen: frozenset[tuple[str, str]] = frozenset(),
) -> Target:
    if isinstance(binding, PlainImport):
        m = resolve_module(ctx, importer, binding.top, 0)
    elif isinstance(binding, ModuleAlias):
        m = resolve_module(ctx, importer, binding.dotted, 0)
    else:
        m = resolve_module(ctx, importer, binding.module, binding.level)
        if isinstance(m, TExternal):
            return TExternal(f"{m.dotted}.{binding.name}", m.kind)
        if isinstance(m, TUnresolved):
            return TUnresolved(m.reason, f"{m.ref}.{binding.name}", m.candidates)
        return lookup_in_module(ctx, m, binding.name, seen)
    if isinstance(m, TModule) and m.reason in (
        "module",
        "relative",
        "package-over-module",
    ):
        return TModule(m.path, m.package_dir, m.dotted, m.label, "import")
    return m


def resolve_bindings(
    ctx: Context,
    importer: str,
    name: str,
    bindings: list[Binding],
    seen: frozenset[tuple[str, str]] = frozenset(),
) -> Target:
    """Resolve every binding of one name in one scope. Disagreement is refused."""
    unique = list(dict.fromkeys(bindings))
    targets = [resolve_binding(ctx, importer, b, seen) for b in unique]
    distinct = list(dict.fromkeys(describe(t) for t in targets))
    if len(distinct) > 1:
        return TUnresolved("ambiguous-binding", name, tuple(distinct))
    return targets[0]


def build_bindings(ctx: Context) -> None:
    ix = ctx.index
    for path, f in ix.python_files.items():
        for imp in f.imports:
            scope = ix.node_at(path, imp.scope, imp.line) or ix.module_of[path]
            table = ctx.bindings.setdefault(scope.node_id, {})
            aliases = dict(imp.aliases)
            if not imp.names:  # `import a.b.c` or `import a.b as c`
                alias = aliases.get(imp.target)
                if alias:
                    table.setdefault(alias, []).append(ModuleAlias(imp.target))
                else:
                    top = imp.target.split(".")[0]
                    table.setdefault(top, []).append(PlainImport(top))
                continue
            for name in imp.names:
                if name == "*":
                    if scope.kind == "module":
                        ctx.stars.setdefault(path, []).append(
                            StarImport(imp.level, imp.target, imp.line)
                        )
                    continue
                local = aliases.get(name, name)
                table.setdefault(local, []).append(
                    FromImport(imp.level, imp.target, name)
                )


# -- IMPORTS edges and dependencies ------------------------------------------


def process_imports(ctx: Context) -> tuple[list[Edge], list[Dependency]]:
    ix = ctx.index
    edges: list[Edge] = []
    deps: dict[tuple[str, str, str, str | None], Dependency] = {}

    def add_dep(dep: Dependency) -> None:
        deps.setdefault((dep.source_file, dep.target, dep.kind, dep.target_path), dep)

    for path, f in ix.python_files.items():
        src = ix.module_of[path]
        for imp in f.imports:
            text = _ref(imp.level, imp.target)
            m = resolve_module(ctx, path, imp.target, imp.level)
            _emit(ctx, src, path, imp.line, text, m, edges, add_dep)
            if isinstance(m, TModule) and m.package_dir is not None:
                for name in imp.names:
                    if name == "*":
                        continue
                    sub = ix.modules.submodule(m.package_dir, name)
                    if sub is None:
                        continue
                    sub_ref = text + name if text.endswith(".") else f"{text}.{name}"
                    sub_t = TModule(sub, None, sub_ref, m.label, "submodule")
                    _emit(
                        ctx,
                        src,
                        path,
                        imp.line,
                        sub_ref,
                        sub_t,
                        edges,
                        add_dep,
                    )
    return edges, list(deps.values())


def _emit(
    ctx: Context,
    src: Node,
    path: str,
    line: int,
    text: str,
    m: TModule | TExternal | TUnresolved,
    edges: list[Edge],
    add: Callable[[Dependency], None],
) -> None:
    if isinstance(m, TModule):
        if m.path is None:
            return  # a namespace package has no node to point at
        dst = _module_node(ctx, m.path)
        edges.append(
            Edge("IMPORTS", src.node_id, dst.node_id, text, line, m.label, m.reason)
        )
        add(Dependency(path, dst.qualified_name, "internal", m.path, line, m.label))
    elif isinstance(m, TExternal):
        add(Dependency(path, m.dotted.split(".")[0], m.kind, None, line, "exact"))
    else:
        edges.append(
            Edge(
                "IMPORTS",
                src.node_id,
                None,
                text,
                line,
                "unresolved",
                m.reason,
                m.candidates,
            )
        )
        add(Dependency(path, text, "unresolved", None, line, "unresolved"))
