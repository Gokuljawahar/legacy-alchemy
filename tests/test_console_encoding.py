"""R1.1: the CLI must not crash when the console cannot encode its symbols.

On Windows a redirected stdout uses the ANSI code page (cp1252 and similar),
which has no ✔ or ⚠. Rich then raised UnicodeEncodeError, for example in
`legacy-alchemy install ... | more`.
"""

from __future__ import annotations

import io
import sys

import pytest

from legacy_alchemy.cli import use_replacement_for_unencodable_output


def test_unencodable_symbols_are_replaced_not_raised(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    raw = io.BytesIO()
    stream = io.TextIOWrapper(raw, encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", stream)

    use_replacement_for_unencodable_output()
    sys.stdout.write("✔ ok ⚠\n")
    sys.stdout.flush()

    assert raw.getvalue() == b"? ok ?\r\n" or raw.getvalue() == b"? ok ?\n"


def test_utf8_streams_are_left_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = io.BytesIO()
    stream = io.TextIOWrapper(raw, encoding="utf-8", errors="strict")
    monkeypatch.setattr(sys, "stdout", stream)

    use_replacement_for_unencodable_output()

    assert sys.stdout.errors == "strict"


def test_streams_without_reconfigure_are_ignored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "stdout", io.StringIO())
    use_replacement_for_unencodable_output()
