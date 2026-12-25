"""COBOL compiler-options lines (`CBL`, `PROCESS`) before the program.

IBM Enterprise COBOL accepts them ahead of IDENTIFICATION DIVISION; every
Bank-of-Z program starts with one. The grammar does not know them, so each
file used to carry one syntax error and counted as partly parsed.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from legacy_alchemy.core.model import ParsedFile
from legacy_alchemy.parsers.registry import get_parser

PARSER = get_parser("cobol")
FIXTURE = (
    Path(__file__).parents[2]
    / "src"
    / "legacy_alchemy"
    / "languages"
    / "cobol"
    / "fixtures"
    / "compiler_options.cbl"
)

pytestmark = pytest.mark.skipif(
    PARSER is None or not getattr(PARSER, "available", False),
    reason="the cobol grammar is not built",
)


def _parse(text: str) -> ParsedFile:
    assert PARSER is not None
    return PARSER.parse_file("compiler_options.cbl", text)


def test_leading_cbl_and_process_lines_are_not_syntax_errors() -> None:
    pf = _parse(FIXTURE.read_text(encoding="utf-8"))
    assert pf.diagnostics == ()


def test_line_numbers_still_point_at_the_original_file() -> None:
    pf = _parse(FIXTURE.read_text(encoding="utf-8"))
    units = {u.qualified_name: u.span.start_line for u in pf.entities}
    assert units["OPTDEMO"] == 5
    assert units["OPTDEMO.PROCESS-ITEM"] == 15
    calls = [(c.callee_text, c.line) for c in pf.calls]
    assert calls == [("PROCESS-ITEM", 12), ("LOGIT", 13)]


def test_an_options_line_later_in_the_file_is_still_reported() -> None:
    # Only the lines before the program are compiler options; a CBL line
    # after other code is an error the user should see.
    lines = FIXTURE.read_text(encoding="utf-8").splitlines(keepends=True)
    moved = lines[2:5] + lines[:2] + lines[5:]
    pf = _parse("".join(moved))
    assert pf.diagnostics != ()


def test_options_after_a_comment_line_are_still_reported() -> None:
    # IBM requires CBL/PROCESS before any comment line
    text = "      * PROCESS the items below\n" + FIXTURE.read_text(encoding="utf-8")
    assert _parse(text).diagnostics != ()
