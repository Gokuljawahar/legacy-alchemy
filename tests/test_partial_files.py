"""A file that did not parse fully must not look empty: its units are
unknown, not absent. The index keeps why (its diagnostics); `index` and
`la_analyze` report it, and fixing or deleting the file clears it."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import relate
from click.testing import CliRunner

from legacy_alchemy import mcp_server as m
from legacy_alchemy.cli import main
from legacy_alchemy.parsers.project import parse_project
from legacy_alchemy.services.indexing import parse_problem
from legacy_alchemy.services.query import open_query
from tests.conftest import MODELS_TL, SERVICE_TL

BROKEN = "def broken\n! not valid\ndef after\n"


@pytest.fixture
def project_with_broken_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, runner: CliRunner
) -> Path:
    src = tmp_path / "src"
    src.mkdir()
    (src / "service.tl").write_text(SERVICE_TL)
    (src / "models.tl").write_text(MODELS_TL)
    (src / "test_broken.tl").write_text(BROKEN)
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(main, ["init", "--name", "demo"]).exit_code == 0
    result = runner.invoke(main, ["index", "src"])
    assert result.exit_code == 0, result.output
    return tmp_path


def _partial(root: Path) -> dict[str, str]:
    with open_query(root / ".legacy-alchemy") as graph:
        return graph.partial_files()


def test_the_project_parser_reports_the_parse_problem(tmp_path: Path) -> None:
    (tmp_path / "bad.tl").write_text(BROKEN, encoding="utf-8", newline="\n")
    (tmp_path / "good.tl").write_text("def f\n", encoding="utf-8", newline="\n")
    files = {f.path: f for f in parse_project(tmp_path).files}
    assert parse_problem(files["bad.tl"].diagnostics) == "parse errors on 1 line(s)"
    assert parse_problem(files["good.tl"].diagnostics) == ""


def test_index_records_the_partial_file(project_with_broken_file: Path) -> None:
    assert _partial(project_with_broken_file) == {
        "test_broken.tl": "parse errors on 1 line(s)"
    }


def test_index_says_the_units_are_unknown_not_absent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, runner: CliRunner
) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (src / "test_broken.tl").write_text(BROKEN)
    monkeypatch.chdir(tmp_path)
    runner.invoke(main, ["init"])
    out = " ".join(runner.invoke(main, ["index", "src"]).output.split())
    assert "1 file(s) not fully parsed" in out
    assert "unknown, not absent" in out
    assert "test_broken.tl parse errors on 1 line(s)" in out


def test_la_analyze_reports_the_partial_file(project_with_broken_file: Path) -> None:
    out = json.loads(m.la_analyze(str(project_with_broken_file), source="src"))
    assert out["not_fully_parsed"] == {"test_broken.tl": "parse errors on 1 line(s)"}


def test_a_clean_project_reports_none(
    analysed_project: Path, runner: CliRunner
) -> None:
    assert _partial(analysed_project) == {}
    out = runner.invoke(main, ["index", "src"]).output
    assert "not fully parsed" not in out


def test_the_problem_goes_away_once_the_file_is_fixed(
    project_with_broken_file: Path, runner: CliRunner
) -> None:
    (project_with_broken_file / "src" / "test_broken.tl").write_text("def test_ok\n")
    assert runner.invoke(main, ["index", "src"]).exit_code == 0
    assert _partial(project_with_broken_file) == {}


def test_a_deleted_broken_file_loses_its_problem(
    project_with_broken_file: Path, runner: CliRunner
) -> None:
    (project_with_broken_file / "src" / "test_broken.tl").unlink()
    assert runner.invoke(main, ["index", "src"]).exit_code == 0
    assert _partial(project_with_broken_file) == {}


# --- Python is not a legacy language (prompt 02b) ---------------------------


def test_python_files_are_not_indexed_and_the_output_says_why(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, runner: CliRunner
) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.tl").write_text("def a\n", encoding="utf-8")
    (src / "tool.py").write_text("def tool():\n    pass\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(main, ["init"]).exit_code == 0
    out = " ".join(runner.invoke(main, ["index", "src"]).output.split())
    assert "1 files: testlang 1" in out
    assert "1 Python file(s) not indexed: not a legacy language" in out
    data = json.loads(m.la_analyze(str(tmp_path), source="src"))
    assert data["not_a_legacy_language"] == ["tool.py"]


def test_python_files_from_an_earlier_index_are_dropped_and_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, runner: CliRunner
) -> None:
    """A project indexed when Python was parsed still opens; the next index
    drops those files and says so."""
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.tl").write_text("def a\n", encoding="utf-8")
    (src / "old.py").write_text("x = 1\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(main, ["init"]).exit_code == 0
    assert runner.invoke(main, ["index", "src"]).exit_code == 0
    legacy = tmp_path / ".legacy-alchemy"
    graph_path = legacy / "code.rl"
    conn = relate.connect(str(graph_path))
    try:
        conn.execute(
            """
            CREATE (:File {key: 'file:old.py', project_id: 1, row_id: 99,
                path: 'old.py', language: 'python', sha256: $sha, lines: 1,
                size_bytes: 6, parser: 'OldPythonParser', parser_version: '1',
                parse_status: 'parsed', parse_error: '', diagnostics_json: '[]',
                facts_json: null, parsed_at: ''})
            """,
            {"sha": "0" * 64},
        )
        conn.commit()
    finally:
        conn.close()
    assert runner.invoke(main, ["status"]).exit_code == 0  # still opens
    out = " ".join(runner.invoke(main, ["index", "src"]).output.split())
    assert "1 removed" in out
    assert "1 Python file(s) not indexed: not a legacy language" in out
    with open_query(legacy) as graph:
        assert "old.py" not in {file["relative_path"] for file in graph.all_files()}


def test_a_folder_with_only_python_says_why_nothing_was_indexed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, runner: CliRunner
) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.py").write_text("x = 1\n", encoding="utf-8")
    (src / "b.py").write_text("y = 2\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(main, ["init"]).exit_code == 0
    out = " ".join(runner.invoke(main, ["index", "src"]).output.split())
    assert "No supported source files found." in out
    assert "2 Python file(s) not indexed: not a legacy language" in out
