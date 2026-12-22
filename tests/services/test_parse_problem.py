"""parse_problem: why a file's symbols may be incomplete, from its diagnostics."""

from __future__ import annotations

import pytest

from legacy_alchemy.core.model import Diagnostic
from legacy_alchemy.services.indexing import parse_problem


def d(message: str, line: int | None = None, severity: str = "error") -> Diagnostic:
    return Diagnostic("a.x", line, message, severity=severity)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("diagnostics", "expected"),
    [
        ((d("SyntaxError: invalid syntax", 3),), "SyntaxError at line 3"),
        ((d("SyntaxError: invalid syntax"),), "SyntaxError"),
        (
            (d("grammar 'powerscript' is not built; run `x`"),),
            "not parsed: grammar 'powerscript' is not built; run `x`",
        ),
        (
            (d("syntax error (lines 4-7)", 4), d("syntax error (line 12)", 12)),
            "parse errors on 5 line(s)",
        ),
        ((d("missing identifier", 9),), "parse errors on 1 line(s)"),
        ((d("just a note", 2, severity="warning"),), ""),
        ((), ""),
    ],
)
def test_parse_problem(diagnostics: tuple[Diagnostic, ...], expected: str) -> None:
    assert parse_problem(diagnostics) == expected
