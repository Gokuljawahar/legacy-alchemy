"""Resolve the names written in call sites and base-class lists.

One entry point, `NameResolver.resolve_expr`, serves both. It follows Python's
scoping rules where they decide the answer (`exact`), falls back to stated
project-wide rules where they do not (`heuristic`), and otherwise reports why it
could not decide (`unresolved`). It never picks between equally good candidates.
"""

from __future__ import annotations

import builtins
from dataclasses import replace

from legacy_alchemy.graph.resolver.imports import (
    Context,
    lookup_in_module,
    node_target,
    resolve_bindings,
    resolve_module,
)
from legacy_alchemy.graph.resolver.model import Node, Resolution
from legacy_alchemy.graph.resolver.targets import (
    Target,
    TExternal,
    TModule,
    TNode,
    TUnresolved,
    chain,
    describe,
    fold,
)
from legacy_alchemy.parsers.base import DYNAMIC_CALLEE

BUILTINS = frozenset(dir(builtins))
_SELF_NAMES = ("self", "cls")
_CALLABLE_KINDS = ("function", "class", "method")


class NameResolver:
    def __init__(self, ctx: Context) -> None:
        self.ctx = ctx
        self.ix = ctx.index
        self._bases: dict[str, list[Target]] = {}
        self._module_level: dict[str, list[Node]] | None = None
        self._methods: dict[str, list[Node]] | None = None
        self._subclasses: dict[str, list[Node]] | None = None

    # -- project-wide indexes (built on first use) --------------------------

    def _module_level_defs(self, name: str) -> list[Node]:
        if self._module_level is None:
            table: dict[str, list[Node]] = {}
            for n in self.ix.nodes:
                if n.path not in self.ix.python_files or n.kind not in (
                    "function",
                    "class",
                ):
                    continue
                parent = self.ix.parent(n)
                if parent is not None and parent.kind == "module":
                    table.setdefault(n.entity.name, []).append(n)
            self._module_level = table
        return self._module_level.get(name, [])

    def _methods_named(self, name: str) -> list[Node]:
        if self._methods is None:
            table: dict[str, list[Node]] = {}
            for n in self.ix.nodes:
                if n.path in self.ix.python_files and n.kind == "method":
                    table.setdefault(n.entity.name, []).append(n)
            self._methods = table
        return self._methods.get(name, [])

    # -- names in scope ------------------------------------------------------

    def lookup_name(self, from_node: Node, name: str) -> Target | None:
        """What *name* means in the scopes visible from *from_node*, or None."""
        for scope in self.ix.visible_scopes(from_node):
            defs = [
                n
                for n in self.ix.named_children(scope, name)
                if n.kind in _CALLABLE_KINDS
            ]
            bound = self.ctx.bindings.get(scope.node_id, {}).get(name, [])
            if defs and bound:
                imported = [
                    describe(resolve_bindings(self.ctx, from_node.path, name, [b]))
                    for b in bound
                ]
                return TUnresolved(
                    "multiple-bindings",
                    name,
                    tuple([n.node_id for n in defs] + imported),
                )
            if defs:
                return node_target(defs, "scope")
            if bound:
                t = resolve_bindings(self.ctx, from_node.path, name, bound)
                if (
                    isinstance(t, TNode)
                    and t.label == "exact"
                    and t.reason == "module-attr"
                ):
                    return replace(t, reason="import")
                return t
        return self._lookup_star(self.ix.module_of[from_node.path], name)[0]

    def _lookup_star(self, module: Node, name: str) -> tuple[Target | None, str | None]:
        """Names that a `from m import *` in this file might supply.

        A star import's real export list depends on `__all__` and on run-time
        state, so a match is `heuristic`, and a name that might come from a
        module we cannot see is reported as such instead of as unknown.

        Returns `(target, opaque)`. `target` is a definite answer from a module
        in the project (a heuristic match, or an ambiguity). `opaque` names a
        star-imported module that might supply the name but cannot be checked
        (external, unresolved or partially parsed). Builtins are checked before
        `opaque` is used, so a star import that shadows a builtin goes unnoticed.
        """
        providers: list[TNode] = []
        opaque: list[str] = []
        for star in self.ctx.stars.get(module.path, []):
            m = resolve_module(self.ctx, module.path, star.module, star.level)
            if isinstance(m, TModule) and m.path is not None:
                if name.startswith("_"):
                    continue
                t = lookup_in_module(self.ctx, m, name)
                if isinstance(t, TNode):
                    providers.append(t)
                elif isinstance(t, TUnresolved) and t.reason == "partial-module":
                    opaque.append(f"{m.path}(partial)")
            else:
                opaque.append(m.dotted if isinstance(m, TModule | TExternal) else m.ref)
        distinct = {p.node.node_id: p for p in providers}
        if len(distinct) == 1:
            only = next(iter(distinct.values()))
            label, reason = fold(only.label, only.reason, "heuristic", "star-import")
            return TNode(only.node, label, reason), None
        if len(distinct) > 1:
            return TUnresolved("ambiguous-star", name, tuple(sorted(distinct))), None
        return None, (opaque[0] if opaque else None)

    # -- classes ---------------------------------------------------------------

    def bases_of(self, cls: Node) -> list[Target]:
        cached = self._bases.get(cls.node_id)
        if cached is not None:
            return cached
        self._bases[cls.node_id] = []  # guards against inheritance cycles
        out: list[Target] = []
        scope = self.ix.parent(cls) or cls
        for text in cls.entity.bases:
            # `class C(object)` adds nothing to member lookup; do not treat the
            # builtin as an opaque external base (unless the project shadows it).
            if text == "object" and self.lookup_name(scope, "object") is None:
                continue
            out.append(self.resolve_base(scope, text))
        self._bases[cls.node_id] = out
        return out

    def resolve_base(self, scope: Node, text: str) -> Target:
        if "(" in text:
            return TUnresolved("dynamic-base", text)
        t = self.resolve_expr(scope, text.split("[")[0], call=False)
        if isinstance(t, TNode) and t.node.kind != "class":
            return TUnresolved("base-not-a-class", text)
        if isinstance(t, TModule):
            return TUnresolved("base-not-a-class", text)
        return t

    def class_member(
        self,
        cls: Node,
        name: str,
        direct_reason: str,
        seen: frozenset[str] = frozenset(),
    ) -> Target:
        """`name` on *cls* or, failing that, on its bases (left to right)."""
        own = [
            n for n in self.ix.named_children(cls, name) if n.kind in _CALLABLE_KINDS
        ]
        if own:
            return node_target(own, direct_reason)
        bases = self.bases_of(cls)
        opaque: list[str] = []
        for base in bases:
            if (
                isinstance(base, TNode)
                and base.node.kind == "class"
                and base.node.node_id not in seen | {cls.node_id}
            ):
                found = self.class_member(
                    base.node, name, "inherited", seen | {cls.node_id}
                )
                if isinstance(found, TNode):
                    multi = len(bases) > 1
                    label, reason = fold(
                        base.label,
                        base.reason,
                        "heuristic" if multi else "exact",
                        "mro-approx" if multi else "inherited",
                    )
                    label, reason = fold(label, reason, found.label, found.reason)
                    return TNode(found.node, label, reason)
                if isinstance(found, TUnresolved) and found.reason == "external-base":
                    opaque.extend(found.candidates)
            else:
                opaque.append(describe(base))
        if opaque:
            return TUnresolved("external-base", name, tuple(opaque))
        return TUnresolved("attribute-not-found", name)

    def _resolve_super(self, from_node: Node, text: str) -> Target:
        attr = text[len("super().") :]
        if "." in attr:
            return TUnresolved("unknown-receiver", text)
        cls = self.ix.enclosing_class(from_node)
        if cls is None:
            return TUnresolved("super-outside-class", text)
        bases = self.bases_of(cls)
        if not bases:
            return TUnresolved("builtin", "object." + attr)
        opaque: list[str] = []
        for base in bases:
            if isinstance(base, TNode) and base.node.kind == "class":
                found = self.class_member(base.node, attr, "super-member")
                if isinstance(found, TNode):
                    multi = len(bases) > 1
                    label, reason = fold(
                        base.label,
                        base.reason,
                        "heuristic" if multi else "exact",
                        "super-mro-approx" if multi else "super-single-base",
                    )
                    label, reason = fold(label, reason, found.label, found.reason)
                    if label == "exact":
                        reason = "super-single-base"  # exact implies one base
                    return TNode(found.node, label, reason)
                if isinstance(found, TUnresolved) and found.reason == "external-base":
                    opaque.extend(found.candidates)
            else:
                opaque.append(describe(base))
        if opaque:
            return TUnresolved("external-base", text, tuple(opaque))
        return TUnresolved("attribute-not-found", text)

    # -- expressions -----------------------------------------------------------

    def resolve_expr(self, from_node: Node, text: str, *, call: bool = True) -> Target:
        """Resolve a dotted name as written in *from_node* (a call target or a base)."""
        if text == DYNAMIC_CALLEE:
            return TUnresolved("dynamic", text)
        if text.startswith("super()."):
            return self._resolve_super(from_node, text)
        parts = text.split(".")
        first = parts[0]
        if first in _SELF_NAMES and len(parts) >= 2:
            cls = self.ix.enclosing_class(from_node)
            if cls is not None and self.lookup_name(from_node, first) is None:
                if len(parts) > 2:
                    return TUnresolved("unknown-receiver", text)
                return self._with_overrides(
                    cls, parts[1], self.class_member(cls, parts[1], "self-method")
                )
        found = self.lookup_name(from_node, first)
        if found is not None:
            return self._walk(found, parts[1:], text)
        return self._unbound(from_node, first, parts, text, call)

    # -- subclasses -----------------------------------------------------------

    def _subclass_index(self) -> dict[str, list[Node]]:
        """Direct project subclasses of each project class, by class node id."""
        if self._subclasses is None:
            table: dict[str, list[Node]] = {}
            for n in self.ix.nodes:
                if n.kind != "class" or n.path not in self.ix.python_files:
                    continue
                for base in self.bases_of(n):
                    if isinstance(base, TNode) and base.node.kind == "class":
                        table.setdefault(base.node.node_id, []).append(n)
            self._subclasses = table
        return self._subclasses

    def overriders(self, cls: Node, name: str) -> list[Node]:
        """Definitions of *name* in project subclasses of *cls*, at any depth.

        `self.name()` inside *cls* runs the subclass's version whenever the
        object is an instance of that subclass.
        """
        index = self._subclass_index()
        found: dict[str, Node] = {}
        seen = {cls.node_id}
        queue = list(index.get(cls.node_id, []))
        while queue:
            sub = queue.pop(0)
            if sub.node_id in seen:
                continue
            seen.add(sub.node_id)
            own = [
                n
                for n in self.ix.named_children(sub, name)
                if n.kind in _CALLABLE_KINDS
            ]
            if own:
                found[own[-1].node_id] = own[-1]
            queue.extend(index.get(sub.node_id, []))
        return [found[k] for k in sorted(found)]

    def _with_overrides(self, cls: Node, name: str, target: Target) -> Target:
        """Downgrade a `self.name` target that a project subclass overrides.

        Static binding to the class's own definition is only certain when no
        subclass redefines the name. Otherwise the call may run the override,
        so the label is at best `heuristic`, and the overrides are listed.
        Subclasses outside the project cannot be seen and are not considered.
        """
        if not isinstance(target, TNode):
            return target
        over = self.overriders(cls, name)
        if not over:
            return target
        reason = "may-be-overridden" if target.label == "exact" else target.reason
        return replace(
            target,
            label="heuristic",
            reason=reason,
            candidates=tuple(n.node_id for n in over),
        )

    def _unbound(
        self, from_node: Node, first: str, parts: list[str], text: str, call: bool
    ) -> Target:
        """A first name that no scope or import defines."""
        if first in BUILTINS:
            return TUnresolved("builtin", text)
        _, opaque = self._lookup_star(self.ix.module_of[from_node.path], first)
        if opaque is not None:
            return TUnresolved(f"possible-star-import:{opaque}", text)
        if len(parts) == 1:
            defs = self._module_level_defs(first)
            if len(defs) == 1:
                return TNode(defs[0], "heuristic", "unique-name")
            if len(defs) > 1:
                return TUnresolved(
                    "ambiguous-name", text, tuple(sorted(n.node_id for n in defs))
                )
            return TUnresolved("unknown-name", text)
        if call and len(parts) == 2:
            methods = self._methods_named(parts[1])
            if len(methods) == 1:
                return TNode(methods[0], "heuristic", "unique-method-name")
            if len(methods) > 1:
                return TUnresolved(
                    "ambiguous-method", text, tuple(sorted(n.node_id for n in methods))
                )
        return TUnresolved("unknown-receiver", text)

    def _walk(self, start: Target, rest: list[str], text: str) -> Target:
        """Follow `.attr` steps from a resolved first name."""
        t: Target = start
        i = 0
        while i < len(rest):
            name = rest[i]
            if isinstance(t, TExternal):
                return TExternal(".".join([t.dotted, *rest[i:]]), t.kind)
            if isinstance(t, TUnresolved):
                return replace(t, ref=text)
            if isinstance(t, TModule):
                t = lookup_in_module(self.ctx, t, name)
            elif t.node.kind == "class":
                found = self.class_member(t.node, name, "class-member")
                t = chain(t, found)
            else:
                return TUnresolved("function-attribute", text)
            i += 1
        if isinstance(t, TModule):
            return TUnresolved("call-of-module", text)
        return t


def label_of(t: Target) -> Resolution:
    return t.label if isinstance(t, TNode | TModule) else "unresolved"
