"""What did we miss? The parts of a module that no business rule cites.

A part is a paragraph, function, event or step: the smallest unit that runs
code. This is arithmetic on the graph and the citations; no model is asked.

It finds what a spec leaves out, not whether it is right. A part without a rule
can be fine (opening a file, an exit paragraph), and a cited part can hold a
second rule that nobody wrote down. A person or the Reviewer decides.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

from legacy_alchemy.services.query import CodePart, QueryService
from legacy_alchemy.services.specs import SpecViews, modules


def _order(part: CodePart) -> tuple[bool, int]:
    """What is known to change data first, else as in the source."""
    return (not any(d.startswith("writes") for d in part.does), part.start_line)


def uncited(
    graph: QueryService, module_path: str, citations: Iterable[Mapping[str, Any]]
) -> tuple[int, list[CodePart]]:
    """(how many parts the module has, those that no citation touches)."""
    ranges = [
        (c["start_line"], c["end_line"]) for c in citations if c["path"] == module_path
    ]
    parts = graph.code_parts(module_path)
    missed = [p for p in parts if not any(p.touches(a, b) for a, b in ranges)]
    return len(parts), sorted(missed, key=_order)


def citations_of(body: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """Every citation in a spec."""
    return [c for rule in body.get("rules", ()) for c in rule["citations"]]


#: outdated: the source changed, so the cited line numbers mean nothing.
#: unknown: nothing in the file was recognised as code. It may still hold rules
State = Literal["checked", "outdated", "no spec", "unknown"]


@dataclass(frozen=True)
class Coverage:
    module_path: str
    language: str
    state: State
    parts: int
    uncited: tuple[CodePart, ...] = ()
    #: why the file could not be read completely: it may have more parts
    unread: str = ""


def coverage(views: SpecViews) -> list[Coverage]:
    """Every indexed file, in the order of their paths: a file that nothing
    is known about is listed too, or the report would call it complete."""
    graph = views.graph
    unread = graph.partial_files()
    with_units = set(modules(graph))
    out = []
    for meta in graph.all_files():
        path, language = meta["relative_path"], meta["language"]
        why = unread.get(path, "")
        spec = views.current(path) if path in with_units else None
        total, missed = uncited(graph, path, citations_of(spec.body) if spec else ())
        state: State = "checked"
        if path not in with_units:
            state, why = "unknown", why or "no program units were found in it"
        elif spec is None or spec.status == "rejected":
            state = "no spec"
        elif spec.status == "stale" or spec.source_sha256 != meta["sha256"]:
            state = "outdated"
        gaps = tuple(missed) if state == "checked" else ()
        out.append(Coverage(path, language, state, total, gaps, why))
    return out
