"""COBOL strategy: PERFORM, CALL and COPY.

Rules (reason codes in brackets):

PERFORM P (scope "local") resolves inside the caller's program only.
- one paragraph or section named P in the program: exact [perform]
- several, one of them in the caller's section: exact [perform-same-section]
  (COBOL lets an unqualified paragraph name repeat across sections; a
  reference from inside a section means that section's paragraph)
- several otherwise: unresolved [ambiguous-paragraph], with candidates
- none: unresolved [paragraph-not-found], or [partial-module] when the file
  did not parse fully, since the paragraph may be in the part that failed

CALL 'PGM', CICS LINK/XCTL PROGRAM('PGM') (scope "program") resolve across
the project, by PROGRAM-ID of a top-level program.
- one program: exact [program-call]
- several: unresolved [ambiguous-program], with candidates
- none: unresolved [program-not-in-project], or [partial-module] when some
  COBOL file did not parse fully

CALL WS-PGM (form "variable") uses the file's ValueBindings for WS-PGM.
- one binding, its VALUE clause, a literal, and no statement that may change
  WS-PGM: resolved as CALL 'value', but heuristic [constant-variable]: a write
  to a group item that contains WS-PGM is not visible (the model has no data
  hierarchy yet), so the value is likely, not certain
- WS-PGM may be changed, all values are literals: unresolved
  [variable-several-values], candidates = programs for those values
- WS-PGM may be changed to a value that is not a literal, or it has no VALUE:
  unresolved [variable-not-constant] / [variable-value-unknown]

COPY M resolves to a copybook file whose name without suffix is M.
- one: exact [copybook]; several: unresolved [ambiguous-copybook] (the
  compiler's library search order decides, which the project does not state);
  none: unresolved [copybook-not-in-project]
"""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import ClassVar

from legacy_alchemy.core.model import CallSite, ValueBinding
from legacy_alchemy.graph.resolver.index import Index
from legacy_alchemy.graph.resolver.model import Edge, Node, Resolution
from legacy_alchemy.graph.resolver.strategy import (
    StrategyResult,
    ancestor_of_kind,
    caller_node,
    edge,
)

COPYBOOK_LANGUAGES = frozenset({"copybook"})
_PROGRAM = frozenset({"program"})
_SECTION = frozenset({"section"})
_PERFORMABLE = frozenset({"paragraph", "section"})


def _ids(nodes: list[Node]) -> tuple[str, ...]:
    return tuple(sorted(n.node_id for n in nodes))


class CobolStrategy:
    languages: ClassVar[tuple[str, ...]] = ("cobol",)

    def resolve(self, index: Index) -> StrategyResult:
        files = [
            p for p, f in index.files.items() if f.language == "cobol" and f.entities
        ]
        self._index = index
        self._partial_project = any(index.files[p].diagnostics for p in files)
        self._programs: dict[str, list[Node]] = {}
        for node in index.nodes:
            if node.kind == "program" and node.path in files:
                parent = index.parent(node)
                if parent is not None and parent.kind == "module":
                    self._programs.setdefault(node.entity.name, []).append(node)
        self._copybooks: dict[str, list[Node]] = {}
        for path, f in index.files.items():
            if f.language in COPYBOOK_LANGUAGES:
                stem = PurePosixPath(path).stem.upper()
                self._copybooks.setdefault(stem, []).append(index.module_of[path])

        edges: list[Edge] = []
        for path in files:
            f = index.files[path]
            bindings: dict[str, list[ValueBinding]] = {}
            for b in f.bindings:
                bindings.setdefault(b.name, []).append(b)
            for call in f.calls:
                edges.append(self._call(path, call, bindings))
            for inc in f.includes:
                src = caller_node(index, path, inc.scope, inc.line)
                found = self._copybooks.get(inc.target.upper(), [])
                if len(found) == 1:
                    edges.append(
                        edge(
                            "INCLUDES",
                            src,
                            inc.target,
                            inc.line,
                            found[0],
                            "exact",
                            "copybook",
                        )
                    )
                elif found:
                    edges.append(
                        edge(
                            "INCLUDES",
                            src,
                            inc.target,
                            inc.line,
                            None,
                            "unresolved",
                            "ambiguous-copybook",
                            _ids(found),
                        )
                    )
                else:
                    edges.append(
                        edge(
                            "INCLUDES",
                            src,
                            inc.target,
                            inc.line,
                            None,
                            "unresolved",
                            "copybook-not-in-project",
                        )
                    )
        return StrategyResult(tuple(edges))

    # -- calls ----------------------------------------------------------------

    def _call(
        self, path: str, call: CallSite, bindings: dict[str, list[ValueBinding]]
    ) -> Edge:
        src = caller_node(self._index, path, call.caller, call.line)
        if call.scope == "local":
            return self._perform(path, src, call)
        if call.form == "variable":
            return self._call_variable(src, call, bindings.get(call.callee_text, []))
        return self._call_program(src, call, call.callee_text, "program-call")

    def _perform(self, path: str, src: Node, call: CallSite) -> Edge:
        index = self._index
        program = ancestor_of_kind(index, src, _PROGRAM)
        found = [
            n
            for n in index.nodes
            if n.path == path
            and n.kind in _PERFORMABLE
            and n.entity.name == call.callee_text
            and program is not None
            and ancestor_of_kind(index, n, _PROGRAM) is program
        ]
        text, line = call.callee_text, call.line
        if len(found) == 1:
            return edge("CALLS", src, text, line, found[0], "exact", "perform")
        if len(found) > 1:
            section = ancestor_of_kind(index, src, _SECTION)
            same = [n for n in found if index.parent(n) is section]
            if section is not None and len(same) == 1:
                return edge(
                    "CALLS", src, text, line, same[0], "exact", "perform-same-section"
                )
            return edge(
                "CALLS",
                src,
                text,
                line,
                None,
                "unresolved",
                "ambiguous-paragraph",
                _ids(found),
            )
        reason = (
            "partial-module" if index.files[path].diagnostics else "paragraph-not-found"
        )
        return edge("CALLS", src, text, line, None, "unresolved", reason)

    def _call_program(
        self,
        src: Node,
        call: CallSite,
        name: str,
        found_reason: str,
        found_label: Resolution = "exact",
    ) -> Edge:
        found = self._programs.get(name, [])
        text, line = call.callee_text, call.line
        if len(found) == 1:
            return edge("CALLS", src, text, line, found[0], found_label, found_reason)
        if found:
            return edge(
                "CALLS",
                src,
                text,
                line,
                None,
                "unresolved",
                "ambiguous-program",
                _ids(found),
            )
        reason = "partial-module" if self._partial_project else "program-not-in-project"
        return edge("CALLS", src, text, line, None, "unresolved", reason)

    def _call_variable(
        self, src: Node, call: CallSite, bindings: list[ValueBinding]
    ) -> Edge:
        text, line = call.callee_text, call.line
        initial = [b for b in bindings if b.initial]
        if len(bindings) == 1 and len(initial) == 1 and initial[0].value is not None:
            return self._call_program(
                src, call, initial[0].value, "constant-variable", "heuristic"
            )
        if not initial and not bindings:
            return edge(
                "CALLS", src, text, line, None, "unresolved", "variable-value-unknown"
            )
        values = {b.value for b in bindings}
        if None in values:
            return edge(
                "CALLS", src, text, line, None, "unresolved", "variable-not-constant"
            )
        candidates = [
            n for v in sorted(v for v in values if v) for n in self._programs.get(v, [])
        ]
        return edge(
            "CALLS",
            src,
            text,
            line,
            None,
            "unresolved",
            "variable-several-values",
            _ids(candidates),
        )
