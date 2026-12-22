"""`legacy-alchemy run` asks before starting agents; the real agent is never
started in tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from click.testing import CliRunner

from legacy_alchemy.cli import main
from legacy_alchemy.store import open_store

from .helpers import make_project


def test_run_asks_first_and_starts_nothing_when_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    legacy = make_project(tmp_path)
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(main, ["run"], input="n\n")
    assert result.exit_code != 0
    assert "use your subscription" in result.output
    with open_store(legacy / "state.db", backup=False) as store:
        assert store.runs.for_project(1) == []
    assert not (legacy / "workflow.db").exists()


def test_run_needs_an_index(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    assert runner.invoke(main, ["init", "--name", "demo"]).exit_code == 0
    result = runner.invoke(main, ["run", "--yes"])
    assert result.exit_code == 1
    assert "analyze" in result.output
