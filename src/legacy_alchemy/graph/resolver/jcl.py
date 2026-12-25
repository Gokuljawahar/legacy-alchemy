"""JCL strategy: the program and the procedure each step runs.

EXEC PGM=X (scope "program") runs the COBOL program whose PROGRAM-ID is X.
- one: exact [program-call]; several: unresolved [ambiguous-program];
  none: unresolved [program-not-in-project] (system utilities such as
  IEFBR14 and SORT are never in the project), or [partial-module] when some
  COBOL file did not parse fully

EXEC PROC=X and EXEC X (scope "any") run the procedure X: an in-stream PROC in
the same file wins, as it does for the system; otherwise a cataloged procedure
anywhere in the project.
- one: exact [procedure]; several in the project: unresolved
  [ambiguous-procedure] (the JCLLIB search order decides, which the project
  does not state); none: unresolved [procedure-not-in-project]
"""

from __future__ import annotations

from typing import ClassVar

from legacy_alchemy.graph.resolver.index import Index
from legacy_alchemy.graph.resolver.model import Edge, Node
from legacy_alchemy.graph.resolver.strategy import (
    StrategyResult,
    caller_node,
    edge,
    files_of,
)

_RUNS_PROGRAMS = frozenset({"cobol"})


def _ids(nodes: list[Node]) -> tuple[str, ...]:
    return tuple(sorted(n.node_id for n in nodes))


class JclStrategy:
    languages: ClassVar[tuple[str, ...]] = ("jcl",)

    def resolve(self, index: Index) -> StrategyResult:
        programs: dict[str, list[Node]] = {}
        procedures: dict[str, list[Node]] = {}
        for node in index.nodes:
            language = index.files[node.path].language
            parent = index.parent(node)
            if language in _RUNS_PROGRAMS and node.kind == "program":
                if parent is not None and parent.kind == "module":
                    programs.setdefault(node.entity.name, []).append(node)
            elif language in self.languages and node.kind == "procedure":
                procedures.setdefault(node.entity.name, []).append(node)
        partial = any(
            f.language in _RUNS_PROGRAMS and f.status == "partial"
            for f in index.files.values()
        )

        edges: list[Edge] = []
        for path in files_of(index, self):
            for call in index.files[path].calls:
                src = caller_node(index, path, call.caller, call.line)
                text, line = call.callee_text, call.line
                if call.scope == "program":
                    found = programs.get(text, [])
                    if len(found) == 1:
                        e = edge(
                            "CALLS", src, text, line, found[0], "exact", "program-call"
                        )
                    elif found:
                        e = edge(
                            "CALLS",
                            src,
                            text,
                            line,
                            None,
                            "unresolved",
                            "ambiguous-program",
                            _ids(found),
                        )
                    else:
                        reason = (
                            "partial-module" if partial else "program-not-in-project"
                        )
                        e = edge("CALLS", src, text, line, None, "unresolved", reason)
                else:
                    found = procedures.get(text, [])
                    here = [n for n in found if n.path == path]
                    pick = here if here else found
                    if len(pick) == 1:
                        e = edge(
                            "CALLS", src, text, line, pick[0], "exact", "procedure"
                        )
                    elif pick:
                        e = edge(
                            "CALLS",
                            src,
                            text,
                            line,
                            None,
                            "unresolved",
                            "ambiguous-procedure",
                            _ids(pick),
                        )
                    else:
                        e = edge(
                            "CALLS",
                            src,
                            text,
                            line,
                            None,
                            "unresolved",
                            "procedure-not-in-project",
                        )
                edges.append(e)
        return StrategyResult(tuple(edges))
