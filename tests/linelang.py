"""A very small line-based language for tests that only need "some module".

Used by the workflow, store, session and CLI tests. It is fast, needs no
grammar, and lives in `tests/` only. It never ships in `src/`.

Syntax, one statement per line::

    def NAME      starts a function; it ends before the next `def` or at the end
    call NAME     a call to NAME from the function above (or from the module)
    ! text        a syntax error on this line: the file is only partly parsed

A file is one module, named after its path (`pkg/a.tl` -> `pkg.a`). `call NAME` resolves
to the one function called NAME in the project: exact when there is one, unresolved
(with the candidates) when there are several or none. This gives the workflow tests
the file dependencies they need. Tests about resolving and queries use COBOL and
PowerBuilder instead.
"""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import ClassVar

from legacy_alchemy.graph import resolver
from legacy_alchemy.graph.resolver.index import Index
from legacy_alchemy.graph.resolver.strategy import (
    StrategyResult,
    caller_node,
    edge,
    files_of,
)
from legacy_alchemy.parsers.base import CallSite, Diagnostic, Entity, ParsedFile, Span
from legacy_alchemy.parsers.registry import ParserRegistry, default_registry

EXTENSION = ".tl"
LANGUAGE = "testlang"


class LineLangParser:
    language = LANGUAGE
    extensions = (EXTENSION,)
    version = "1"

    def parse_file(self, relative_path: str, source: str) -> ParsedFile:
        module = (
            PurePosixPath(relative_path).with_suffix("").as_posix().replace("/", ".")
        )
        lines = source.splitlines()
        total = source.count("\n") + 1  # as the other parsers count
        entities = [
            Entity(
                kind="module",
                name=module.rsplit(".", 1)[-1],
                qualified_name=module,
                span=Span(relative_path, 1, total),
                parent=None,
            )
        ]
        calls: list[CallSite] = []
        problems: list[Diagnostic] = []
        current = module
        starts: list[tuple[int, str, str]] = []  # (start line, name, qualified name)
        for number, line in enumerate(lines, start=1):
            if line.startswith("!"):
                problems.append(
                    Diagnostic(relative_path, number, f"syntax error (line {number})")
                )
                continue
            word, _, rest = line.strip().partition(" ")
            name = rest.strip()
            if word == "def" and name:
                current = f"{module}.{name}"
                starts.append((number, name, current))
            elif word == "call" and name:
                calls.append(CallSite(caller=current, callee_text=name, line=number))
        for i, (start, name, qualified) in enumerate(starts):
            end = starts[i + 1][0] - 1 if i + 1 < len(starts) else total
            entities.append(
                Entity(
                    kind="function",
                    name=name,
                    qualified_name=qualified,
                    span=Span(relative_path, start, end),
                    parent=module,
                    signature=f"def {name}",
                )
            )
        return ParsedFile(
            path=relative_path,
            language=LANGUAGE,
            lines=total,
            sha256="",
            entities=tuple(entities),
            calls=tuple(calls),
            diagnostics=tuple(problems),
        )


class LineLangStrategy:
    languages: ClassVar[tuple[str, ...]] = (LANGUAGE,)

    def resolve(self, index: Index) -> StrategyResult:
        by_name: dict[str, list[str]] = {}
        for node in index.nodes:
            if node.kind == "function" and index.files[node.path].language == LANGUAGE:
                by_name.setdefault(node.entity.name, []).append(node.node_id)
        edges = []
        for path in files_of(index, self):
            for call in index.files[path].calls:
                src = caller_node(index, path, call.caller, call.line)
                found = sorted(by_name.get(call.callee_text, []))
                if len(found) == 1:
                    edges.append(
                        edge(
                            "CALLS",
                            src,
                            call.callee_text,
                            call.line,
                            index.by_id[found[0]],
                            "exact",
                            "test-language",
                        )
                    )
                else:
                    edges.append(
                        edge(
                            "CALLS",
                            src,
                            call.callee_text,
                            call.line,
                            None,
                            "unresolved",
                            "no-target" if not found else "ambiguous",
                            tuple(found),
                        )
                    )
        return StrategyResult(edges=tuple(edges))


def register_line_language(registry: ParserRegistry | None = None) -> None:
    """Add the test language to *registry* and to the resolver (once per process)."""
    (registry or default_registry()).add(LineLangParser)
    if not any(isinstance(s, LineLangStrategy) for s in resolver.STRATEGIES):
        resolver.STRATEGIES = (*resolver.STRATEGIES, LineLangStrategy())
        resolver.resolve.__defaults__ = (resolver.STRATEGIES,)
