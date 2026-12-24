"""A file that did not parse fully must not look empty: its units are
unknown, not absent. The index keeps why (its diagnostics); `index` and
`la_analyze` report it, and fixing or deleting the file clears it."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from legacy_alchemy import mcp_server as m
from legacy_alchemy.cli import main
from legacy_alchemy.parsers.project import parse_project
from legacy_alchemy.services.indexing import parse_problem
from legacy_alchemy.services.query import open_query
from tests.conftest import MODELS_PY, SERVICE_PY

BROKEN = "import os\n\ndef broken(:\n    pass\n"


@pytest.fixture
def project_with_broken_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, runner: CliRunner
) -> Path:
    src = tmp_path / "src"
    src.mkdir()
    (src / "service.py").write_text(SERVICE_PY)
    (src / "models.py").write_text(MODELS_PY)
    (src / "test_broken.py").write_text(BROKEN)
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(main, ["init", "--name", "demo"]).exit_code == 0
    result = runner.invoke(main, ["index", "src"])
    assert result.exit_code == 0, result.output
    return tmp_path


def _partial(root: Path) -> dict[str, str]:
    with open_query(root / ".legacy-alchemy") as graph:
        return graph.partial_files()


def test_the_project_parser_reports_the_parse_problem(tmp_path: Path) -> None:
    (tmp_path / "bad.py").write_text(BROKEN, encoding="utf-8", newline="\n")
    (tmp_path / "good.py").write_text(
        "def f():\n    return 1\n", encoding="utf-8", newline="\n"
    )
    files = {f.path: f for f in parse_project(tmp_path).files}
    assert parse_problem(files["bad.py"].diagnostics) == "SyntaxError at line 3"
    assert parse_problem(files["good.py"].diagnostics) == ""


def test_index_records_the_partial_file(project_with_broken_file: Path) -> None:
    assert _partial(project_with_broken_file) == {
        "test_broken.py": "SyntaxError at line 3"
    }


def test_index_says_the_units_are_unknown_not_absent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, runner: CliRunner
) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (src / "test_broken.py").write_text(BROKEN)
    monkeypatch.chdir(tmp_path)
    runner.invoke(main, ["init"])
    out = " ".join(runner.invoke(main, ["index", "src"]).output.split())
    assert "1 file(s) not fully parsed" in out
    assert "unknown, not absent" in out
    assert "test_broken.py SyntaxError at line 3" in out


def test_la_analyze_reports_the_partial_file(project_with_broken_file: Path) -> None:
    out = json.loads(m.la_analyze(str(project_with_broken_file), source="src"))
    assert out["not_fully_parsed"] == {"test_broken.py": "SyntaxError at line 3"}


def test_a_clean_project_reports_none(
    analysed_project: Path, runner: CliRunner
) -> None:
    assert _partial(analysed_project) == {}
    out = runner.invoke(main, ["index", "src"]).output
    assert "not fully parsed" not in out


def test_the_problem_goes_away_once_the_file_is_fixed(
    project_with_broken_file: Path, runner: CliRunner
) -> None:
    (project_with_broken_file / "src" / "test_broken.py").write_text(
        "def test_ok():\n    assert True\n"
    )
    assert runner.invoke(main, ["index", "src"]).exit_code == 0
    assert _partial(project_with_broken_file) == {}


def test_a_deleted_broken_file_loses_its_problem(
    project_with_broken_file: Path, runner: CliRunner
) -> None:
    (project_with_broken_file / "src" / "test_broken.py").unlink()
    assert runner.invoke(main, ["index", "src"]).exit_code == 0
    assert _partial(project_with_broken_file) == {}
