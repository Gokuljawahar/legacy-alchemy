"""Parsers and resolvers by language.

The default registry holds a `QueryDrivenParser` for every language that has a
grammar and a query, and the resolver of every language that has one; the
languages come from `legacy_alchemy.languages.find_languages`. Tests build their
own registries, or add a parser to the default one.
"""

from __future__ import annotations

from collections.abc import Iterable
from functools import cache
from pathlib import PurePosixPath
from typing import Any

from legacy_alchemy.languages import Language, find_languages
from legacy_alchemy.parsers.base import LanguageParser
from legacy_alchemy.parsers.query_driven import QueryDrivenParser


class ParserRegistryError(Exception):
    """Two parsers claim the same language or file extension."""


class ParserRegistry:
    def __init__(self, languages: Iterable[Language] = ()) -> None:
        self._by_language: dict[str, LanguageParser] = {}
        self._by_extension: dict[str, LanguageParser] = {}
        self._resolvers: list[Any] = []
        for lang in languages:
            parser = QueryDrivenParser(lang) if lang.grammar and lang.query else None
            self.add(parser, lang.resolver)

    def add(self, parser: LanguageParser | None, resolver: Any = None) -> None:
        """Add a parser, its language's resolver, or both."""
        if resolver is not None:
            self._resolvers.append(resolver)
        if parser is None:
            return
        if parser.language in self._by_language:
            raise ParserRegistryError(f"Language {parser.language!r} is claimed twice")
        for ext in parser.extensions:
            if ext in self._by_extension:
                owner = self._by_extension[ext].language
                raise ParserRegistryError(
                    f"Extension {ext!r} is claimed by {owner!r} and {parser.language!r}"
                )
        self._by_language[parser.language] = parser
        for ext in parser.extensions:
            self._by_extension[ext] = parser

    def get_parser(self, language: str) -> LanguageParser | None:
        return self._by_language.get(language)

    def get_parser_for(self, path: str) -> LanguageParser | None:
        """The parser for *path*'s suffix (case-insensitive), or None."""
        return self._by_extension.get(PurePosixPath(path).suffix.lower())

    def all_parsers(self) -> list[LanguageParser]:
        return [self._by_language[k] for k in sorted(self._by_language)]

    def resolvers(self) -> tuple[Any, ...]:
        return tuple(self._resolvers)


@cache
def default_registry() -> ParserRegistry:
    return ParserRegistry(find_languages().languages.values())


def get_parser_for(path: str) -> LanguageParser | None:
    return default_registry().get_parser_for(path)


def get_parser(language: str) -> LanguageParser | None:
    return default_registry().get_parser(language)


def all_parsers() -> list[LanguageParser]:
    return default_registry().all_parsers()
