"""Register a `QueryDrivenParser` for every catalog language with a query file.

A language is added by its catalog entry, its `queries/<lang>.scm` and its
fixtures; no Python file changes (R2.2). Python is not listed here: it keeps
its `ast` parser, which is more precise.
"""

from __future__ import annotations

from legacy_alchemy import grammars
from legacy_alchemy.parsers.query_driven import QueryDrivenParser
from legacy_alchemy.parsers.registry import register


def _class_name(language_id: str) -> str:
    return "".join(p.capitalize() for p in language_id.split("_")) + "Parser"


def _parser_classes() -> dict[str, type[QueryDrivenParser]]:
    classes: dict[str, type[QueryDrivenParser]] = {}
    for spec in sorted(grammars.catalog().languages.values(), key=lambda s: s.id):
        if not spec.grammar or not spec.query:
            continue
        if not (grammars.QUERIES_DIR / spec.query).is_file():
            continue
        name = _class_name(spec.id)
        cls = type(
            name,
            (QueryDrivenParser,),
            {
                "language_id": spec.id,
                "language": spec.id,
                "extensions": tuple(e.lower() for e in spec.extensions),
                "__module__": __name__,
                "__qualname__": name,
                "__doc__": f"{spec.label}, parsed with {spec.query}.",
            },
        )
        classes[name] = register(cls)
    return classes


globals().update(_parser_classes())
