"""`legacy-alchemy search`: unit names, spec purposes and rule statements.

Spec purposes and rule statements are checked with written specs in
tests/workflow/test_spec_views.py.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from click.testing import CliRunner

from legacy_alchemy.cli import main


def test_search_requires_init(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, runner: CliRunner
) -> None:
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(main, ["search", "x"])
    assert "No legacy-alchemy project found" in result.output


def test_search_before_analyze(initialised_project: Path, runner: CliRunner) -> None:
    result = runner.invoke(main, ["search", "x"])
    assert result.exit_code == 0
    assert "No pipeline state found" in result.output


def test_search_finds_units_by_name(analysed_project: Path, runner: CliRunner) -> None:
    result = runner.invoke(main, ["search", "user"])
    assert result.exit_code == 0
    out = " ".join(result.output.split())
    assert "models.py:1-2" in out and "User" in out  # class User
    assert "get_user" in out
    assert "result(s)" in out


def test_search_miss(analysed_project: Path, runner: CliRunner) -> None:
    result = runner.invoke(main, ["search", "zzzqq"])
    assert result.exit_code == 0
    assert "Nothing matched" in result.output


def test_search_limit(analysed_project: Path, runner: CliRunner) -> None:
    result = runner.invoke(main, ["search", "user", "--limit", "1"])
    assert result.exit_code == 0
    assert "1 result(s)" in result.output


def test_search_text_is_not_a_query_language(
    analysed_project: Path, runner: CliRunner
) -> None:
    """Plain text: an unbalanced quote is just a character."""
    result = runner.invoke(main, ["search", '"unclosed'])
    assert result.exit_code == 0
    assert "Nothing matched" in result.output
