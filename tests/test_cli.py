"""Tests for the legacy-alchemy CLI."""

from __future__ import annotations

import os
from pathlib import Path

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


def test_analyze_creates_graph_db(tmp_path: Path) -> None:
    project_root, src_dir = _setup_project(tmp_path)
    runner = CliRunner()
    orig = os.getcwd()
    try:
        os.chdir(project_root)
        runner.invoke(main, ["analyze", str(src_dir)])
    finally:
        os.chdir(orig)
    assert (project_root / ".legacy-alchemy" / "code.rl").exists()


def test_analyze_all_modules_spec_ready(tmp_path: Path) -> None:
    from legacy_alchemy.state import MigrationState, ModuleStatus

    project_root, src_dir = _setup_project(tmp_path)
    runner = CliRunner()
    orig = os.getcwd()
    try:
        os.chdir(project_root)
        runner.invoke(main, ["analyze", str(src_dir)])
    finally:
        os.chdir(orig)
    with MigrationState() as state:
        state.load(project_root / ".legacy-alchemy")
        statuses = {m.status for m in state.modules.values()}
    assert statuses == {ModuleStatus.SPEC_READY}


def test_analyze_creates_spec_files(tmp_path: Path) -> None:
    project_root, src_dir = _setup_project(tmp_path)
    runner = CliRunner()
    orig = os.getcwd()
    try:
        os.chdir(project_root)
        runner.invoke(main, ["analyze", str(src_dir)])
    finally:
        os.chdir(orig)
    specs = list((project_root / ".legacy-alchemy" / "specs").glob("*.md"))
    assert len(specs) == 2


# ---------------------------------------------------------------------------
# status
# ---------------------------------------------------------------------------


def test_status_before_analyze(tmp_path: Path) -> None:
    runner = CliRunner()
    runner.invoke(main, ["init", str(tmp_path)])
    orig = os.getcwd()
    try:
        os.chdir(tmp_path)
        result = runner.invoke(main, ["status"])
    finally:
        os.chdir(orig)
    assert "No pipeline state found" in result.output


def test_status_after_analyze(tmp_path: Path) -> None:
    project_root, src_dir = _setup_project(tmp_path)
    runner = CliRunner()
    orig = os.getcwd()
    try:
        os.chdir(project_root)
        runner.invoke(main, ["analyze", str(src_dir)])
        result = runner.invoke(main, ["status"])
    finally:
        os.chdir(orig)
    assert "spec_ready" in result.output
    assert "completed" in result.output


# ---------------------------------------------------------------------------
# spec subcommands
# ---------------------------------------------------------------------------


def test_spec_list_before_analyze(tmp_path: Path) -> None:
    runner = CliRunner()
    runner.invoke(main, ["init", str(tmp_path)])
    orig = os.getcwd()
    try:
        os.chdir(tmp_path)
        result = runner.invoke(main, ["spec", "list"])
    finally:
        os.chdir(orig)
    assert "No specs generated yet" in result.output


def test_spec_list_after_analyze(tmp_path: Path) -> None:
    project_root, src_dir = _setup_project(tmp_path)
    runner = CliRunner()
    orig = os.getcwd()
    try:
        os.chdir(project_root)
        runner.invoke(main, ["analyze", str(src_dir)])
        result = runner.invoke(main, ["spec", "list"])
    finally:
        os.chdir(orig)
    assert ".md" in result.output


def test_spec_show(tmp_path: Path) -> None:
    project_root, src_dir = _setup_project(tmp_path)
    runner = CliRunner()
    orig = os.getcwd()
    try:
        os.chdir(project_root)
        runner.invoke(main, ["analyze", str(src_dir)])
        specs = list((project_root / ".legacy-alchemy" / "specs").glob("*.md"))
        result = runner.invoke(main, ["spec", "show", specs[0].stem])
    finally:
        os.chdir(orig)
    assert "Language-Agnostic Spec" in result.output


def test_spec_export(tmp_path: Path) -> None:
    project_root, src_dir = _setup_project(tmp_path)
    export_dir = tmp_path / "exported"
    runner = CliRunner()
    orig = os.getcwd()
    try:
        os.chdir(project_root)
        runner.invoke(main, ["analyze", str(src_dir)])
        result = runner.invoke(main, ["spec", "export", str(export_dir)])
    finally:
        os.chdir(orig)
    assert result.exit_code == 0
    assert len(list(export_dir.glob("*.md"))) == 2
