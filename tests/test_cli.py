"""Tests for the legacy-alchemy CLI."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from click.testing import CliRunner

from legacy_alchemy.cli import main

# ---------------------------------------------------------------------------
# version
# ---------------------------------------------------------------------------


def test_version() -> None:
    runner = CliRunner()
    result = runner.invoke(main, ["--version"])
    assert result.exit_code == 0
    assert "0.1.0" in result.output


# ---------------------------------------------------------------------------
# init
# ---------------------------------------------------------------------------


def test_init_creates_config(tmp_path: Path) -> None:
    runner = CliRunner()
    result = runner.invoke(main, ["init", str(tmp_path)])
    assert result.exit_code == 0
    assert (tmp_path / ".legacy-alchemy" / "config.toml").exists()


def test_init_works_when_target_is_on_another_drive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def other_drive(path: object, start: object = None) -> str:
        raise ValueError("path is on mount 'C:', start on mount 'D:'")

    monkeypatch.setattr("legacy_alchemy.init.os.path.relpath", other_drive)
    result = CliRunner().invoke(main, ["init", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert (tmp_path / ".legacy-alchemy" / "config.toml").exists()


def test_init_creates_ignore_file(tmp_path: Path) -> None:
    runner = CliRunner()
    runner.invoke(main, ["init", str(tmp_path)])
    assert (tmp_path / ".legacyignore").exists()


def test_init_default_name_is_dirname(tmp_path: Path) -> None:
    runner = CliRunner()
    runner.invoke(main, ["init", str(tmp_path)])
    config = (tmp_path / ".legacy-alchemy" / "config.toml").read_text()
    assert tmp_path.name in config


def test_init_custom_name(tmp_path: Path) -> None:
    runner = CliRunner()
    runner.invoke(main, ["init", str(tmp_path), "--name", "my-project"])
    config = (tmp_path / ".legacy-alchemy" / "config.toml").read_text()
    assert "my-project" in config


def test_init_already_initialized_warns(tmp_path: Path) -> None:
    runner = CliRunner()
    runner.invoke(main, ["init", str(tmp_path)])
    result = runner.invoke(main, ["init", str(tmp_path)])
    assert "Already initialized" in result.output


def test_init_force_reinitializes(tmp_path: Path) -> None:
    runner = CliRunner()
    runner.invoke(main, ["init", str(tmp_path), "--name", "first"])
    runner.invoke(main, ["init", str(tmp_path), "--name", "second", "--force"])
    config = (tmp_path / ".legacy-alchemy" / "config.toml").read_text()
    assert "second" in config


def test_init_nonexistent_directory() -> None:
    runner = CliRunner()
    result = runner.invoke(main, ["init", "/nonexistent/path/xyz"])
    assert result.exit_code != 0 or "does not exist" in result.output


# ---------------------------------------------------------------------------
# info
# ---------------------------------------------------------------------------


def test_info_without_init(tmp_path: Path) -> None:
    runner = CliRunner()
    orig = os.getcwd()
    try:
        os.chdir(tmp_path)
        result = runner.invoke(main, ["info"])
    finally:
        os.chdir(orig)
    assert "No legacy-alchemy project found" in result.output


def test_info_after_init(tmp_path: Path) -> None:
    runner = CliRunner()
    runner.invoke(main, ["init", str(tmp_path), "--name", "demo"])
    orig = os.getcwd()
    try:
        os.chdir(tmp_path)
        result = runner.invoke(main, ["info"])
    finally:
        os.chdir(orig)
    assert "demo" in result.output


# ---------------------------------------------------------------------------
# analyze
# ---------------------------------------------------------------------------


def _setup_project(tmp_path: Path) -> tuple[Path, Path]:
    """Init a project and create a minimal src tree. Returns (project_root, src_dir)."""
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    (src_dir / "models.py").write_text(
        "class User:\n"
        "    def authenticate(self, password: str) -> bool:\n"
        "        return True\n"
    )
    (src_dir / "service.py").write_text(
        "from models import User\n\n"
        "def get_user(uid: int) -> User:\n"
        "    return User()\n"
    )
    runner = CliRunner()
    runner.invoke(main, ["init", str(tmp_path)])
    return tmp_path, src_dir


def test_analyze_requires_init(tmp_path: Path) -> None:
    runner = CliRunner()
    orig = os.getcwd()
    try:
        os.chdir(tmp_path)
        result = runner.invoke(main, ["analyze"])
    finally:
        os.chdir(orig)
    assert "No legacy-alchemy project found" in result.output


def test_analyze_creates_state_db(tmp_path: Path) -> None:
    project_root, src_dir = _setup_project(tmp_path)
    runner = CliRunner()
    orig = os.getcwd()
    try:
        os.chdir(project_root)
        result = runner.invoke(main, ["analyze", str(src_dir)])
    finally:
        os.chdir(orig)
    assert result.exit_code == 0
    assert (project_root / ".legacy-alchemy" / "state.db").exists()


def test_analyze_builds_the_index_and_cypher_builds_the_export(tmp_path: Path) -> None:
    """Task 11: relate is only an export, made from SQLite when Cypher needs it."""
    from legacy_alchemy import mcp_server as m

    project_root, src_dir = _setup_project(tmp_path)
    runner = CliRunner()
    orig = os.getcwd()
    try:
        os.chdir(project_root)
        runner.invoke(main, ["analyze", str(src_dir)])
    finally:
        os.chdir(orig)
    legacy = project_root / ".legacy-alchemy"
    assert (legacy / "state.db").exists()
    assert not (legacy / "code.rl").exists()
    out = json.loads(
        m.la_graph_cypher(str(project_root), "MATCH (f:File) RETURN count(f) AS n")
    )
    assert out["rows"] == [{"n": 2}]
    assert (legacy / "code.rl").exists()


def test_index_prints_what_it_found(tmp_path: Path) -> None:
    project_root, src_dir = _setup_project(tmp_path)
    out = " ".join(_run(project_root, ["index", str(src_dir)]).output.split())
    assert "2 files: python 2" in out
    assert "2 parsed, 0 unchanged, 0 removed" in out
    assert "3 units" in out
    assert "calls connected" in out and "not connected" in out
    again = " ".join(_run(project_root, ["index", str(src_dir)]).output.split())
    assert "0 parsed, 2 unchanged" in again


def test_analyze_is_another_name_for_index(tmp_path: Path) -> None:
    project_root, src_dir = _setup_project(tmp_path)
    out = _run(project_root, ["analyze", str(src_dir)]).output
    assert "2 files" in out and "units" in out


def test_analyze_writes_no_specs(tmp_path: Path) -> None:
    project_root, src_dir = _setup_project(tmp_path)
    _run(project_root, ["analyze", str(src_dir)])
    specs_dir = project_root / ".legacy-alchemy" / "specs"
    assert not specs_dir.exists() or not list(specs_dir.glob("*.md"))


def _run(project_root: Path, args: list[str]):
    runner = CliRunner()
    orig = os.getcwd()
    try:
        os.chdir(project_root)
        return runner.invoke(main, args)
    finally:
        os.chdir(orig)


#: a spec of models.py as a coding agent writes it through la_spec_write
GOOD_SPEC = {
    "purpose": "Defines the User entity.",
    "responsibilities": ["User.authenticate checks a password."],
    "rules": [
        {
            "id": "BR-MODELS-001",
            "title": "Authentication",
            "statement": "Authentication currently always succeeds.",
            "citations": [{"path": "models.py", "start_line": 2, "end_line": 3}],
            "confidence": "high",
        }
    ],
    "inputs_outputs": "A password string in, a boolean out.",
    "error_handling": "None.",
    "migration_notes": "Replace the stub with real verification.",
}


def _analyzed(tmp_path: Path):
    project_root, src_dir = _setup_project(tmp_path)
    _run(project_root, ["analyze", str(src_dir)])
    return project_root, src_dir


def _with_one_spec(tmp_path: Path) -> Path:
    """models.py has a draft spec, written through the MCP tools."""
    from legacy_alchemy import mcp_server as m

    project_root, _ = _analyzed(tmp_path)
    d = str(project_root)
    m.la_spec_context(d, "models.py")
    saved = json.loads(m.la_spec_write(d, "models.py", json.dumps(GOOD_SPEC)))
    assert saved["saved"] is True, saved
    return project_root


# ---------------------------------------------------------------------------
# status
# ---------------------------------------------------------------------------


def test_status_before_analyze(tmp_path: Path) -> None:
    runner = CliRunner()
    runner.invoke(main, ["init", str(tmp_path)])
    result = _run(tmp_path, ["status"])
    assert "No pipeline state found" in result.output


def test_status_after_analyze(tmp_path: Path) -> None:
    project_root = _with_one_spec(tmp_path)
    out = _run(project_root, ["status"]).output
    assert "0 of 2 modules accepted" in out
    assert "in progress" in out and "missing" in out


# ---------------------------------------------------------------------------
# spec subcommands
# ---------------------------------------------------------------------------


def test_spec_list_before_analyze(tmp_path: Path) -> None:
    runner = CliRunner()
    runner.invoke(main, ["init", str(tmp_path)])
    result = _run(tmp_path, ["spec", "list"])
    assert "No specs generated yet" in result.output


def test_spec_list_after_write(tmp_path: Path) -> None:
    project_root = _with_one_spec(tmp_path)
    out = _run(project_root, ["spec", "list"]).output
    assert "models.py" in out and "service.py" not in out


def test_spec_show(tmp_path: Path) -> None:
    project_root = _with_one_spec(tmp_path)
    result = _run(project_root, ["spec", "show", "models.py"])
    assert "Defines the User entity" in result.output
    assert "BR-MODELS-001" in result.output and "models.py:2-3" in result.output


def test_spec_export(tmp_path: Path) -> None:
    project_root = _with_one_spec(tmp_path)
    export_dir = tmp_path / "exported"
    result = _run(project_root, ["spec", "export", str(export_dir)])
    assert result.exit_code == 0
    assert [p.name for p in export_dir.glob("*.md")] == ["models.py.md"]


def test_spec_views_do_not_read_old_spec_files(tmp_path: Path) -> None:
    """The Markdown files are output only; a file of the old spec system is
    not shown."""
    project_root, _ = _analyzed(tmp_path)
    specs = project_root / ".legacy-alchemy" / "specs"
    specs.mkdir(exist_ok=True)
    (specs / "models.py.md").write_text("# old\n", encoding="utf-8")
    assert "No specs generated yet" in _run(project_root, ["spec", "list"]).output
    shown = _run(project_root, ["spec", "show", "models.py"])
    assert shown.exit_code == 1 and "Spec not found" in shown.output


def test_reanalyze_drops_deleted_files(tmp_path: Path) -> None:
    from legacy_alchemy.services.query import open_query

    project_root, src_dir = _analyzed(tmp_path)
    (src_dir / "service.py").unlink()
    _run(project_root, ["analyze", str(src_dir)])
    with open_query(project_root / ".legacy-alchemy") as graph:
        assert [f["relative_path"] for f in graph.all_files()] == ["models.py"]
