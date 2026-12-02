"""Characterization tests for `legacy-alchemy search`.

They pin current behaviour, including quirks, so later refactors are visible.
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


def test_search_hit_lists_matching_modules(
    analysed_project: Path, runner: CliRunner
) -> None:
    result = runner.invoke(main, ["search", "models"])
    assert result.exit_code == 0
    assert "models.py" in result.output
    assert "test_models.py" in result.output
    assert "result(s)" in result.output


def test_search_miss(analysed_project: Path, runner: CliRunner) -> None:
    result = runner.invoke(main, ["search", "zzzqq"])
    assert result.exit_code == 0
    assert "No modules matched" in result.output


def test_search_limit(analysed_project: Path, runner: CliRunner) -> None:
    result = runner.invoke(main, ["search", "models", "--limit", "1"])
    assert result.exit_code == 0
    assert "1 result(s)" in result.output


def test_search_invalid_fts_syntax_is_reported_as_no_match(
    analysed_project: Path, runner: CliRunner
) -> None:
    """QUIRK: an unbalanced FTS5 phrase does not raise or explain. It prints
    "No modules matched". The error is swallowed somewhere in
    `MigrationState.search_summaries`."""
    result = runner.invoke(main, ["search", '"unclosed'])
    assert result.exit_code == 0
    assert "No modules matched" in result.output
