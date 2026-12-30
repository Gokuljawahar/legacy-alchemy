"""PowerBuilder strategy: ancestors, events and member calls.

The owner of code is the object or control whose event or function contains it.
Names are case-folded by the parser.

INHERITS (`global type w_orders from w_sheet`, `type cb_ok from u_cb within`):
- one object of that name in the project: exact [ancestor]; several:
  unresolved [ambiguous-ancestor]; none: unresolved [ancestor-not-in-project]
  (a system class such as `window`, or a library outside the project)

CALLS, by how the call is written:
- `Open(w_x)`, `OpenSheet(w_x, ...)` (scope "program"): the object w_x,
  rules as for an ancestor [open-object]
- `call super::ue_x` (qualifier SUPER): ue_x in the owner's ancestor chain,
  nearest first: exact [super-call]
- `call w_base::ue_x` where w_base is an ancestor of the owner: as super::,
  from w_base up: exact [super-call]
- `parent.of_x()`, `this.of_x()`, `dw_1.of_x()`: the receiver is the owner's
  object, the owner, or a control of the owner's object; then as unqualified.
  Any other receiver is a variable whose type the parser does not know:
  unresolved [receiver-type-unknown]
- `of_x()`: a function named of_x on the owner, then its object, then
  their ancestors: exact [own-member] or [inherited-member]; heuristic
  [overridden-in-descendant] when an object that inherits from the one found
  defines it again (dynamic dispatch may pick that one). Only a call written
  as an event call (`this.Event ue_x()`, `call w_x::ue_x`; names_event) may
  also reach an event: a plain `Close(this)` is the system function Close,
  never the window's close event
- `f_x()` where f_x is a global function (an object from function_object, a
  `.srf` file): its function, by parameter count: exact [global-function]
- `create n_x`: the object or control n_x: exact [create-object]
- `TriggerEvent(x, "ue_x")` (form "literal"): an event named ue_x found as
  above, heuristic [event-by-name], since the receiver argument is not read
- anything else: unresolved [not-in-project] (system functions such as
  MessageBox, or members of system classes)
"""

from __future__ import annotations

from dataclasses import dataclass

from legacy_alchemy.core.model import CallSite
from legacy_alchemy.graph.resolver.index import Index
from legacy_alchemy.graph.resolver.model import Edge, EdgeKind, Node
from legacy_alchemy.graph.resolver.strategy import (
    StrategyResult,
    ancestor_of_kind,
    caller_node,
    edge,
)

_OWNERS = frozenset({"object", "control"})
_MEMBERS = frozenset({"function", "event"})
_EVENTS = frozenset({"event"})
_FUNCTIONS = frozenset({"function"})


def _ids(nodes: list[Node]) -> tuple[str, ...]:
    return tuple(sorted(n.node_id for n in nodes))


@dataclass(frozen=True)
class _Choice:
    """A member chosen for a call; `node` None means unresolved for `reason`."""

    node: Node | None
    inherited: bool
    reason: str = ""
    candidates: tuple[str, ...] = ()


class Resolver:
    languages: tuple[str, ...] = ()  # set by legacy_alchemy.languages

    def resolve(self, index: Index) -> StrategyResult:
        self._index = index
        files = [
            p
            for p, f in index.files.items()
            if f.language == "powerbuilder" and f.entities
        ]
        file_set = set(files)
        self._objects: dict[str, list[Node]] = {}
        owners: list[Node] = []
        for node in index.nodes:
            if node.path in file_set and node.kind in _OWNERS:
                owners.append(node)
                if node.kind == "object":
                    self._objects.setdefault(node.entity.name, []).append(node)

        edges: list[Edge] = []
        self._ancestor: dict[str, Node] = {}
        for node in owners:
            for base in node.entity.bases:
                found = self._objects.get(base, [])
                line = node.entity.span.start_line
                edges.append(
                    self._by_name("INHERITS", node, base, line, found, "ancestor")
                )
                if len(found) == 1 and found[0] is not node:
                    self._ancestor.setdefault(node.node_id, found[0])

        for path in files:
            for call in index.files[path].calls:
                edges.append(self._call(path, call))
        return StrategyResult(tuple(edges))

    # -- helpers ------------------------------------------------------------

    def _by_name(
        self,
        k: EdgeKind,
        src: Node,
        text: str,
        line: int,
        found: list[Node],
        reason: str,
    ) -> Edge:
        if len(found) == 1:
            return edge(k, src, text, line, found[0], "exact", reason)
        if found:
            return edge(
                k,
                src,
                text,
                line,
                None,
                "unresolved",
                f"ambiguous-{reason}",
                _ids(found),
            )
        return edge(k, src, text, line, None, "unresolved", f"{reason}-not-in-project")

    def _chain(self, owner: Node) -> list[Node]:
        """*owner*, then its ancestors, nearest first (cycles stop the walk)."""
        out: list[Node] = []
        cur: Node | None = owner
        while cur is not None and cur not in out:
            out.append(cur)
            cur = self._ancestor.get(cur.node_id)
        return out

    def _members(self, owner: Node, name: str, kinds: frozenset[str]) -> list[Node]:
        return [n for n in self._index.named_children(owner, name) if n.kind in kinds]

    def _descends_from(self, obj: Node, ancestor: Node) -> bool:
        return ancestor in self._chain(obj)[1:]

    def _select(
        self,
        owners: list[Node],
        name: str,
        kinds: frozenset[str],
        arg_count: int | None,
    ) -> _Choice | None:
        """The version of *name* a call with *arg_count* arguments reaches.

        For each place to look (the control, then its object), every version
        along the ancestor chain is collected, nearest first. A version whose
        parameter types equal a nearer one is overridden by it (no parameter
        list counts as one signature). Versions whose
        parameter count differs from the call are dropped. One left is the
        target; several are ambiguous. Argument types are never guessed.
        None: no member of that name anywhere.

        Events cannot be overloaded: the nearest event of that name is the
        target, whatever its parameters. Two in one object (which PowerBuilder
        does not allow) are ambiguous-event.
        """
        if kinds == _EVENTS:
            for start in owners:
                for depth, cls in enumerate(self._chain(start)):
                    found = self._members(cls, name, _EVENTS)
                    if len(found) == 1:
                        return _Choice(found[0], depth > 0)
                    if found:
                        return _Choice(None, False, "ambiguous-event", _ids(found))
            return None
        seen: list[Node] = []
        for start in owners:
            versions: list[tuple[Node, int]] = []
            # signature -> depth of its nearest version; no parameter list (an
            # event declared again at each level) counts as one signature
            nearest: dict[tuple[str, ...] | None, int] = {}
            for depth, cls in enumerate(self._chain(start)):
                for n in self._members(cls, name, kinds):
                    key = n.entity.parameters
                    if key in nearest and nearest[key] < depth:
                        continue  # overridden by a nearer version
                    nearest.setdefault(key, depth)
                    versions.append((n, depth))
            if not versions:
                continue
            seen += [n for n, _ in versions if n not in seen]
            fit = [
                (n, d)
                for n, d in versions
                if arg_count is None
                or n.entity.parameters is None
                or len(n.entity.parameters) == arg_count
            ]
            if len(fit) == 1:
                return _Choice(fit[0][0], fit[0][1] > 0)
            if fit:
                return _Choice(
                    None, False, "ambiguous-overload", _ids([n for n, _ in fit])
                )
        if seen:
            return _Choice(None, False, "no-matching-overload", _ids(seen))
        return None

    def _overridden(self, found: Node, name: str, kinds: frozenset[str]) -> bool:
        """A descendant of *found*'s object redefines it: same name and, where
        both are known, the same parameter types (another count is an
        overload, not an override)."""
        definer = self._index.parent(found)
        if definer is None:
            return False
        params = found.entity.parameters
        for objs in self._objects.values():
            for obj in objs:
                if obj is not definer and self._descends_from(obj, definer):
                    for other in self._members(obj, name, kinds):
                        theirs = other.entity.parameters
                        if params is None or theirs is None or theirs == params:
                            return True
        return False

    # -- calls ----------------------------------------------------------------

    def _call(self, path: str, call: CallSite) -> Edge:
        index = self._index
        src = caller_node(index, path, call.caller, call.line)
        text, line = call.callee_text, call.line
        owner = ancestor_of_kind(index, src, _OWNERS)
        obj = ancestor_of_kind(index, src, frozenset({"object"}))

        if call.scope == "program":
            return self._by_name(
                "CALLS", src, text, line, self._objects.get(text, []), "open-object"
            )

        if call.qualifier == "SUPER":
            if owner is None:
                # an `on m_x.create` block whose m_x the file does not declare
                reason = (
                    "owner-not-declared" if src.kind == "event" else "not-in-project"
                )
                return edge("CALLS", src, text, line, None, "unresolved", reason)
            ancestors = self._chain(owner)[1:]
            if not ancestors:
                return edge(
                    "CALLS",
                    src,
                    text,
                    line,
                    None,
                    "unresolved",
                    "ancestor-not-in-project",
                )
            return self._ancestors_event(src, call, ancestors[0])

        if call.names_event and call.qualifier is not None and owner is not None:
            # `call u_cb::clicked` names an ancestor: as super::, from there up
            named = [
                a for a in self._chain(owner)[1:] if a.entity.name == call.qualifier
            ]
            if named:
                return self._ancestors_event(src, call, named[0])

        starts: list[Node] = [n for n in (owner, obj) if n is not None]
        if call.qualifier is not None:
            receiver = self._receiver(call.qualifier, owner, obj)
            if receiver is None:
                return edge(
                    "CALLS",
                    src,
                    text,
                    line,
                    None,
                    "unresolved",
                    "receiver-type-unknown",
                )
            starts = [receiver]

        # PowerScript calls a function unless the call is written as an event
        # call; Close(this) is the system function, not the close event
        if call.form == "literal" or call.names_event:
            kinds = _EVENTS
        else:
            kinds = _FUNCTIONS
        # TriggerEvent's own arguments say nothing about the event's parameters
        count = None if call.form == "literal" else call.arg_count
        hit = self._select(starts, text, kinds, count)
        if hit is not None and hit.node is None:
            return edge(
                "CALLS", src, text, line, None, "unresolved", hit.reason, hit.candidates
            )
        if hit is not None and hit.node is not None:
            found, inherited = hit.node, hit.inherited
            if call.form == "literal":
                return edge(
                    "CALLS", src, text, line, found, "heuristic", "event-by-name"
                )
            if self._overridden(found, text, kinds):
                return edge(
                    "CALLS",
                    src,
                    text,
                    line,
                    found,
                    "heuristic",
                    "overridden-in-descendant",
                )
            reason = "inherited-member" if inherited else "own-member"
            return edge("CALLS", src, text, line, found, "exact", reason)

        if call.qualifier is None and call.form == "name":
            created = list(self._objects.get(text, []))
            if obj is not None:
                created += [
                    n for n in index.named_children(obj, text) if n.kind == "control"
                ]
            if len(created) == 1:
                if "FUNCTION_OBJECT" in created[0].entity.bases:
                    return self._global_function(src, call, created[0])
                return edge(
                    "CALLS", src, text, line, created[0], "exact", "create-object"
                )
            if created:
                return edge(
                    "CALLS",
                    src,
                    text,
                    line,
                    None,
                    "unresolved",
                    "ambiguous-create-object",
                    _ids(created),
                )
        return edge("CALLS", src, text, line, None, "unresolved", "not-in-project")

    def _ancestors_event(self, src: Node, call: CallSite, start: Node) -> Edge:
        """`call super::x` and `call w_base::x`: the event x from *start* up."""
        text, line = call.callee_text, call.line
        hit = self._select([start], text, _EVENTS, call.arg_count)
        if hit is None:
            return edge("CALLS", src, text, line, None, "unresolved", "not-in-ancestor")
        if hit.node is None:
            return edge(
                "CALLS", src, text, line, None, "unresolved", hit.reason, hit.candidates
            )
        return edge("CALLS", src, text, line, hit.node, "exact", "super-call")

    def _global_function(self, src: Node, call: CallSite, obj: Node) -> Edge:
        """A call of the function a `.srf` file declares, never `create`."""
        text, line = call.callee_text, call.line
        hit = self._select([obj], text, _FUNCTIONS, call.arg_count)
        if hit is not None and hit.node is None:
            return edge(
                "CALLS", src, text, line, None, "unresolved", hit.reason, hit.candidates
            )
        # a file read only in part may show the object but not its function
        target = obj if hit is None or hit.node is None else hit.node
        return edge("CALLS", src, text, line, target, "exact", "global-function")

    def _receiver(
        self, qualifier: str, owner: Node | None, obj: Node | None
    ) -> Node | None:
        if qualifier == "THIS":
            return owner
        if qualifier == "PARENT":
            # In a control's script `parent` is the object the control is in.
            return obj if owner is not None and owner.kind == "control" else None
        if obj is not None:
            controls = [
                n
                for n in self._index.named_children(obj, qualifier)
                if n.kind == "control"
            ]
            if len(controls) == 1:
                return controls[0]
        return None
