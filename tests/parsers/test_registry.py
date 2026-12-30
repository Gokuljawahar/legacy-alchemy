"""Parser registry: parsers and resolvers by language, built from the
language folders (`legacy_alchemy.languages`)."""

from __future__ import annotations

import pytest

from legacy_alchemy.core.model import ParsedFile
from legacy_alchemy.languages import find_languages
from legacy_alchemy.parsers.registry import (
    ParserRegistry,
    ParserRegistryError,
    all_parsers,
    default_registry,
    get_parser,
    get_parser_for,
)


class _Parser:
    version = "1"

    def __init__(self, language: str, *extensions: str) -> None:
        self.language = language
        self.extensions = extensions

    def parse_file(self, relative_path: str, source: str) -> ParsedFile:
        return ParsedFile(path=relative_path, language=self.language, lines=1)


def test_default_registry_has_a_parser_for_each_language_with_a_query() -> None:
    parser = get_parser_for("app/prog.cbl")
    assert parser is not None and parser.language == "cobol"
    assert get_parser("cobol") is parser
    # `testlang` is the tests' own language, added by conftest.
    assert [p.language for p in all_parsers()] == [
        "cobol",
        "jcl",
        "plsql",
        "powerbuilder",
        "testlang",
        "vb6",
    ]
    assert get_parser_for("tool.py") is None  # Python is not a legacy language


def test_default_registry_has_each_languages_resolver() -> None:
    expected = [
        lang.resolver
        for lang in find_languages().languages.values()
        if lang.resolver is not None
    ]
    assert len(expected) == 3
    assert all(r in default_registry().resolvers() for r in expected)


def test_suffix_lookup_is_case_insensitive_and_exact() -> None:
    assert get_parser_for("A.CBL") is get_parser_for("a.cbl")
    assert get_parser_for("a.cblx") is None
    assert get_parser_for("Makefile") is None
    assert get_parser_for("script.js") is None


def test_a_registry_without_languages_is_empty() -> None:
    reg = ParserRegistry()
    assert reg.all_parsers() == [] and reg.resolvers() == ()
    reg.add(_Parser("alpha", ".alp"), resolver="its resolver")
    assert reg.get_parser_for("x/y.ALP") is reg.get_parser("alpha")
    assert reg.resolvers() == ("its resolver",)


def test_a_language_claimed_twice_is_an_error() -> None:
    reg = ParserRegistry()
    reg.add(_Parser("same", ".a"))
    with pytest.raises(ParserRegistryError, match="claimed twice"):
        reg.add(_Parser("same", ".b"))


def test_an_extension_claimed_twice_names_both_languages() -> None:
    reg = ParserRegistry()
    reg.add(_Parser("one", ".x"))
    with pytest.raises(ParserRegistryError, match="'one' and 'two'"):
        reg.add(_Parser("two", ".x"))
