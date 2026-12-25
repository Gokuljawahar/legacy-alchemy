"""Contract suite: every language passes every test here, ours and the ones
installed through the `legacy_alchemy.languages` entry point group.

A language folder is enough to put it under this suite. It must ship
fixtures in `<folder>/fixtures/` (the test language registered by
`tests/linelang.py` keeps them in `tests/parsers/fixtures/<language>/`):

    basic<ext>            a realistic file using the language's main constructs
    basic.expected.json   its expected `ParsedFile.to_dict()`
    syntax_error<ext>     a file the language's grammar rejects
    syntax_error.expected.json

Regenerate expected files with `UPDATE_SNAPSHOTS=1 pytest tests/parsers`, then
review the diff by hand. They are the spec of the parser's output.
"""

from __future__ import annotations

import json
import os
import socket
from pathlib import Path
from typing import Any

import pytest

from legacy_alchemy.graph.resolver import resolve
from legacy_alchemy.languages import find_languages
from legacy_alchemy.parsers.base import LanguageParser, ParsedFile, ParsedProject
from legacy_alchemy.parsers.registry import all_parsers

FIXTURES = Path(__file__).parent / "fixtures"

PARSERS = all_parsers()


#: CI sets this: a language with a query file whose parser cannot run fails the
#: suite instead of being skipped, so a broken query or grammar is never green.
REQUIRE_GRAMMARS = os.environ.get("LEGACY_ALCHEMY_REQUIRE_GRAMMARS") == "1"


def _param(parser: LanguageParser) -> Any:
    # A query-driven parser needs its tree-sitter grammar built on this machine
    # (`legacy-alchemy grammars build <lang>`).
    available = getattr(parser, "available", True)
    return pytest.param(
        parser,
        id=parser.language,
        marks=pytest.mark.skipif(
            not available and not REQUIRE_GRAMMARS,
            reason=f"{parser.language}: {getattr(parser, 'load_error', '')}",
        ),
    )


@pytest.mark.parametrize("parser", PARSERS, ids=[p.language for p in PARSERS])
def test_every_parser_can_run_when_grammars_are_required(
    parser: LanguageParser,
) -> None:
    if not REQUIRE_GRAMMARS:
        pytest.skip("set LEGACY_ALCHEMY_REQUIRE_GRAMMARS=1 (CI does)")
    assert getattr(parser, "available", True), (
        f"{parser.language} cannot parse: {getattr(parser, 'load_error', '')}"
    )


parsers = pytest.mark.parametrize("parser", [_param(p) for p in PARSERS])


def _fixture(parser: LanguageParser, stem: str) -> tuple[Path, Path]:
    lang = find_languages().languages.get(parser.language)
    base = lang.folder / "fixtures" if lang else FIXTURES / parser.language
    sources = [
        base / f"{stem}{ext}"
        for ext in parser.extensions
        if (base / f"{stem}{ext}").exists()
    ]
    assert sources, (
        f"Language {parser.language!r} must ship {base}/"
        f"{stem}{parser.extensions[0]} (see this module's docstring)"
    )
    return sources[0], base / f"{stem}.expected.json"


def _parse(parser: LanguageParser, source_file: Path) -> ParsedFile:
    return parser.parse_file(source_file.name, source_file.read_text(encoding="utf-8"))


def test_at_least_one_parser_is_registered() -> None:
    assert PARSERS


@parsers
def test_declares_its_contract(parser: LanguageParser) -> None:
    assert parser.language == parser.language.lower() and parser.language
    assert parser.extensions and all(e.startswith(".") for e in parser.extensions)
    assert isinstance(parser.version, str) and parser.version


@parsers
@pytest.mark.parametrize("stem", ["basic", "syntax_error"])
def test_output_matches_expected_file(parser: LanguageParser, stem: str) -> None:
    source_file, expected_file = _fixture(parser, stem)
    actual = _parse(parser, source_file).to_dict()
    if os.environ.get("UPDATE_SNAPSHOTS"):
        expected_file.write_text(
            json.dumps(actual, indent=1, ensure_ascii=False) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        return
    assert expected_file.exists(), (
        f"missing {expected_file.name}; run with UPDATE_SNAPSHOTS=1"
    )
    assert actual == json.loads(expected_file.read_text(encoding="utf-8"))


@parsers
def test_syntax_error_fixture_yields_a_diagnostic_not_an_exception(
    parser: LanguageParser,
) -> None:
    source_file, _ = _fixture(parser, "syntax_error")
    parsed = _parse(parser, source_file)
    assert parsed.diagnostics
    assert all(d.path == source_file.name and d.message for d in parsed.diagnostics)


@parsers
def test_output_is_deterministic(parser: LanguageParser) -> None:
    source_file, _ = _fixture(parser, "basic")
    assert _parse(parser, source_file) == _parse(parser, source_file)


@parsers
def test_round_trips_through_json(parser: LanguageParser) -> None:
    source_file, _ = _fixture(parser, "basic")
    parsed = _parse(parser, source_file)
    again = ParsedFile.from_dict(json.loads(json.dumps(parsed.to_dict())))
    assert again == parsed


@parsers
def test_structural_invariants(parser: LanguageParser) -> None:
    source_file, _ = _fixture(parser, "basic")
    parsed = _parse(parser, source_file)
    entities = parsed.entities
    qnames = {e.qualified_name for e in entities}
    assert [e.kind for e in entities].count("module") == 1
    assert entities[0].kind == "module", "the module entity comes first"
    assert parsed.language == parser.language and parsed.path == source_file.name
    for e in entities:
        assert e.name and e.qualified_name
        assert e.span.path == parsed.path
        assert 1 <= e.span.start_line <= e.span.end_line <= parsed.lines, e
        if e.kind != "module":
            assert e.parent in qnames, (
                f"{e.qualified_name} has unknown parent {e.parent}"
            )
    for call in parsed.calls:
        assert call.caller in qnames and call.callee_text and call.line >= 1
    for imp in parsed.imports:
        assert imp.scope in qnames and imp.line >= 1 and imp.source == parsed.path


@parsers
def test_empty_source_does_not_raise(parser: LanguageParser) -> None:
    parsed = parser.parse_file(f"empty{parser.extensions[0]}", "")
    assert [e.kind for e in parsed.entities] == ["module"]


@parsers
def test_parse_does_not_use_the_network(
    parser: LanguageParser, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R1.6: parsers are deterministic and offline."""

    def no_network(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("parser touched the network")

    monkeypatch.setattr(socket, "socket", no_network)
    monkeypatch.setattr(socket, "create_connection", no_network)
    monkeypatch.setattr(socket, "getaddrinfo", no_network)
    source_file, _ = _fixture(parser, "basic")
    _parse(parser, source_file)


@parsers
def test_parse_does_not_read_the_file_system(
    parser: LanguageParser, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Everything a parser needs arrives as arguments."""
    source_file, _ = _fixture(parser, "basic")
    source = source_file.read_text(encoding="utf-8")

    def no_open(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("parser opened a file")

    monkeypatch.setattr(Path, "read_text", no_open)
    monkeypatch.setattr(Path, "read_bytes", no_open)
    monkeypatch.setattr(Path, "open", no_open)
    parser.parse_file(source_file.name, source)


@parsers
def test_every_edge_has_a_reason(parser: LanguageParser) -> None:
    """The language's resolver, run on its own fixture, labels every edge."""
    source_file, _ = _fixture(parser, "basic")
    parsed = _parse(parser, source_file)
    resolved = resolve(ParsedProject(root=".", files=(parsed,)))
    for edge in resolved.edges:
        assert edge.reason, edge
        assert edge.resolution in ("exact", "heuristic", "unresolved"), edge
