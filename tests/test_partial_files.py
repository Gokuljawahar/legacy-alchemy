"""A file that did not parse must not look empty in `ask`.

Interim behaviour until T8 stores `parse_status` with the file and T17 rewrites
`ask`. The wording of the note matches what T17 specified, so T17 only has to
generalise it.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from click.testing import CliRunner

from legacy_alchemy.cli import main
from legacy_alchemy.parsing import ParsedFile
from legacy_alchemy.scanner import parse_problem, scan
from legacy_alchemy.state import MigrationState
from tests.conftest import MODELS_PY, SERVICE_PY

BROKEN = "import os\n\ndef broken(:\n    pass\n"
NOTE = "(partial: SyntaxError at line 3, symbols may be missing)"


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
    result = runner.invoke(main, ["analyze", "src"])
    assert result.exit_code == 0, result.output
    return tmp_path


@pytest.mark.parametrize(
    ("parsed", "expected"),
    [
        (
            ParsedFile(error="SyntaxError: invalid syntax (<unknown>, line 3)"),
            "SyntaxError at line 3",
        ),
        (ParsedFile(error="SyntaxError: something odd"), "SyntaxError"),
        (
            ParsedFile(error="grammar 'powerscript' is not built"),
            "not parsed: grammar 'powerscript' is not built",
        ),
        (
            ParsedFile(parsed=True, error_nodes=4, error_lines=12),
            "parse errors on 12 line(s)",
        ),
        (ParsedFile(parsed=True), ""),
        (
            ParsedFile(),
            "",
        ),  # no grammar for the language at all: inventoried, not broken
    ],
)
def test_parse_problem(parsed: ParsedFile, expected: str) -> None:
    assert parse_problem(parsed) == expected


def test_scanner_exposes_the_parse_problem(tmp_path: Path) -> None:
    (tmp_path / "bad.py").write_text(BROKEN)
    (tmp_path / "good.py").write_text("def f():\n    return 1\n")
    nodes = {n.relative_path: n for n in scan(tmp_path)}
    assert parse_problem(nodes["bad.py"].parsed) == "SyntaxError at line 3"
    assert parse_problem(nodes["good.py"].parsed) == ""


def test_recorded_problems_are_replaced_not_accumulated(tmp_path: Path) -> None:
    state = MigrationState()
    state.open(tmp_path)
    try:
        state.memory_set("qa_engineer:topic", {"keep": True}, agent="qa_engineer")
        state.set_partial_files({"a.py": "SyntaxError at line 1", "b.py": "x"})
        state.set_partial_files({"b.py": "SyntaxError at line 9"})
        assert state.partial_files() == {"b.py": "SyntaxError at line 9"}
        assert state.memory_get("qa_engineer:topic") == {"keep": True}
    finally:
        state.close()


def test_analyze_records_the_partial_file(project_with_broken_file: Path) -> None:
    state = MigrationState()
    state.load(project_with_broken_file / ".legacy-alchemy")
    try:
        assert state.partial_files() == {"test_broken.py": "SyntaxError at line 3"}
    finally:
        state.close()


def test_single_role_answer_marks_the_file_and_warns(
    project_with_broken_file: Path, runner: CliRunner
) -> None:
    result = runner.invoke(
        main, ["ask", "how is this tested?", "--role", "qa_engineer"]
    )
    assert result.exit_code == 0
    out = " ".join(result.output.split())
    assert "Partial files" in out
    assert "symbols are unknown, not absent" in out
    # once in the banner and once next to the file in "Relevant files"
    assert out.count(f"test_broken.py {NOTE}") == 2


def test_multi_agent_answer_has_the_banner_and_the_note(
    project_with_broken_file: Path, runner: CliRunner
) -> None:
    result = runner.invoke(
        main, ["ask", "how is testing covered?", "--no-save", "--max-roles", "5"]
    )
    assert result.exit_code == 0
    out = " ".join(result.output.split())
    assert "Partial files" in out and "1 file(s) did not parse" in out
    assert out.count(f"test_broken.py {NOTE}") >= 2  # banner and a findings list


def test_saved_spec_carries_the_banner(
    project_with_broken_file: Path, runner: CliRunner
) -> None:
    runner.invoke(main, ["ask", "how is testing covered?"])
    saved = (
        project_with_broken_file / ".legacy-alchemy" / "specs" / "testing-covered.md"
    )
    text = saved.read_text()
    assert "Partial files" in text
    assert f"\n> - `test_broken.py` {NOTE}" in text  # banner
    assert f"\n- `test_broken.py` {NOTE}" in text  # the file in a findings list


def test_a_clean_project_gets_no_banner_and_no_note(
    analysed_project: Path, runner: CliRunner
) -> None:
    for args in (
        ["ask", "how is auth tested", "--role", "qa_engineer"],
        ["ask", "payment module", "--no-save"],
    ):
        out = runner.invoke(main, args).output
        assert "artial" not in out and "did not parse" not in out, args


def test_the_note_goes_away_once_the_file_is_fixed_and_reanalysed(
    project_with_broken_file: Path, runner: CliRunner
) -> None:
    (project_with_broken_file / "src" / "test_broken.py").write_text(
        "def test_ok():\n    assert True\n"
    )
    assert runner.invoke(main, ["analyze", "src", "--force"]).exit_code == 0
    state = MigrationState()
    state.load(project_with_broken_file / ".legacy-alchemy")
    try:
        assert state.partial_files() == {}
    finally:
        state.close()
    out = runner.invoke(
        main, ["ask", "how is this tested?", "--role", "qa_engineer"]
    ).output
    assert "Partial files" not in out and "partial:" not in out


def test_a_deleted_broken_file_loses_its_warning(
    project_with_broken_file: Path, runner: CliRunner
) -> None:
    (project_with_broken_file / "src" / "test_broken.py").unlink()
    assert runner.invoke(main, ["analyze", "src", "--force"]).exit_code == 0
    state = MigrationState()
    state.load(project_with_broken_file / ".legacy-alchemy")
    try:
        assert state.partial_files() == {}
    finally:
        state.close()


def test_the_parse_note_is_not_mistaken_for_an_agent_finding(
    project_with_broken_file: Path, runner: CliRunner
) -> None:
    """The note lives in agent_memory. `findings_for_topic` must not pick it up."""
    from legacy_alchemy.agents.question import findings_for_topic

    state = MigrationState()
    state.load(project_with_broken_file / ".legacy-alchemy")
    try:
        assert findings_for_topic("test_broken.py", state) == []
        assert findings_for_topic("broken", state) == []
    finally:
        state.close()
