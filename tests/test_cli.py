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


def test_analyze_leaves_modules_ready_for_llm(tmp_path: Path) -> None:
    from legacy_alchemy.store.progress import MigrationState, ModuleStatus

    project_root, src_dir = _setup_project(tmp_path)
    _run(project_root, ["analyze", str(src_dir)])
    with MigrationState() as state:
        state.load(project_root / ".legacy-alchemy")
        statuses = {m.status for m in state.modules.values()}
    assert statuses == {ModuleStatus.ANALYZED}


def test_analyze_writes_no_specs(tmp_path: Path) -> None:
    project_root, src_dir = _setup_project(tmp_path)
    _run(project_root, ["analyze", str(src_dir)])
    specs_dir = project_root / ".legacy-alchemy" / "specs"
    assert not specs_dir.exists() or not list(specs_dir.glob("*.md"))


# ---------------------------------------------------------------------------
# LLM spec loop (spec_writer): context -> LLM writes -> validate -> save
# ---------------------------------------------------------------------------


def _run(project_root: Path, args: list[str]):
    runner = CliRunner()
    orig = os.getcwd()
    try:
        os.chdir(project_root)
        return runner.invoke(main, args)
    finally:
        os.chdir(orig)


GOOD_SPEC = """# Spec: `models.py`

## Purpose
Defines the User entity.

## Responsibilities
- `User.authenticate` checks a password.

## Business Rules
- Authentication currently always succeeds. (L2-L3)

## Inputs and Outputs
A password string in, a boolean out.

## Dependencies
Used by service.py.

## Data Access
None.

## Error Handling
None.

## Migration Notes
Replace the stub with real verification.

## Open Questions
None.
"""


def _open(project_root: Path):
    from legacy_alchemy.services.query import load_query
    from legacy_alchemy.store.progress import MigrationState

    ld = project_root / ".legacy-alchemy"
    state = MigrationState()
    state.load(ld)
    graph = load_query(ld)
    return ld, state, graph


def _analyzed(tmp_path: Path):
    project_root, src_dir = _setup_project(tmp_path)
    _run(project_root, ["analyze", str(src_dir)])
    return project_root, src_dir


def test_pending_modules_dependencies_first(tmp_path: Path) -> None:
    from legacy_alchemy.agents import spec_writer

    project_root, _ = _analyzed(tmp_path)
    ld, state, graph = _open(project_root)
    try:
        assert spec_writer.pending_modules(graph, state, ld) == [
            "models.py",
            "service.py",
        ]
    finally:
        graph.close()


def test_context_has_graph_facts_and_numbered_source(tmp_path: Path) -> None:
    from legacy_alchemy.agents import spec_writer

    project_root, _ = _analyzed(tmp_path)
    ld, state, graph = _open(project_root)
    try:
        ctx = spec_writer.build_context(graph, state, ld, "service.py")
    finally:
        graph.close()
    assert ctx["context"]["imports"] == ["models.py"]
    assert [s["qualname"] for s in ctx["context"]["symbols"]] == ["get_user"]
    assert ctx["source"].startswith("L1: from models import User")
    assert "## Business Rules" in ctx["template"]


def test_validate_rejects_missing_sections_and_bad_citations() -> None:
    from legacy_alchemy.agents import spec_writer

    errors = spec_writer.validate_spec("## Purpose\nx\n## Business Rules\n- rule\n", 3)
    assert any("Missing sections" in e for e in errors)
    assert any("no source citation" in e for e in errors)
    errors = spec_writer.validate_spec(GOOD_SPEC.replace("(L2-L3)", "(L2-L99)"), 3)
    assert any("outside the file" in e for e in errors)
    assert spec_writer.validate_spec(GOOD_SPEC, 3) == []


def test_save_spec_marks_ready_and_feeds_dependents(tmp_path: Path) -> None:
    from legacy_alchemy.agents import spec_writer
    from legacy_alchemy.store.progress import ModuleStatus

    project_root, _ = _analyzed(tmp_path)
    ld, state, graph = _open(project_root)
    try:
        errors, path = spec_writer.save_spec(graph, state, ld, "models.py", GOOD_SPEC)
        assert errors == [] and path is not None and path.exists()
        mod = state.modules["models.py"]
        assert mod.status == ModuleStatus.SPEC_READY
        assert mod.business_rules == [
            "Authentication currently always succeeds. (L2-L3)"
        ]
        assert spec_writer.pending_modules(graph, state, ld) == ["service.py"]
        ctx = spec_writer.build_context(graph, state, ld, "service.py")
        assert (
            ctx["context"]["dependency_specs"][0]["purpose"]
            == "Defines the User entity."
        )
    finally:
        graph.close()


def test_invalid_spec_is_not_saved(tmp_path: Path) -> None:
    from legacy_alchemy.agents import spec_writer

    project_root, _ = _analyzed(tmp_path)
    ld, state, graph = _open(project_root)
    try:
        errors, path = spec_writer.save_spec(graph, state, ld, "models.py", "# nothing")
    finally:
        graph.close()
    assert errors and path is None
    assert not spec_writer.spec_path(ld, "models.py").exists()


def test_reanalyze_keeps_unchanged_specs_and_requeues_changed(tmp_path: Path) -> None:
    from legacy_alchemy.agents import spec_writer
    from legacy_alchemy.store.progress import ModuleStatus

    project_root, src_dir = _analyzed(tmp_path)
    ld, state, graph = _open(project_root)
    try:
        spec_writer.save_spec(graph, state, ld, "models.py", GOOD_SPEC)
    finally:
        graph.close()
        state.close()

    _run(project_root, ["analyze", str(src_dir), "--force"])
    ld, state, graph = _open(project_root)
    try:
        assert state.modules["models.py"].status == ModuleStatus.SPEC_READY
        assert state.modules["models.py"].business_rules
    finally:
        graph.close()
        state.close()

    (src_dir / "models.py").write_text("class User:\n    pass\n")
    _run(project_root, ["analyze", str(src_dir), "--force"])
    ld, state, graph = _open(project_root)
    try:
        assert state.modules["models.py"].status == ModuleStatus.ANALYZED
        assert "models.py" in spec_writer.pending_modules(graph, state, ld)
        assert state.modules["models.py"].spec_path == ""
    finally:
        graph.close()


def _with_one_spec(tmp_path: Path) -> Path:
    from legacy_alchemy.agents import spec_writer

    project_root, _ = _analyzed(tmp_path)
    ld, state, graph = _open(project_root)
    try:
        spec_writer.save_spec(graph, state, ld, "models.py", GOOD_SPEC)
    finally:
        graph.close()
        state.close()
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
    """Status reads the specs tables; a file of the old spec system counts as
    no spec (the workflow tests check the other states)."""
    project_root = _with_one_spec(tmp_path)
    result = _run(project_root, ["status"])
    assert "0 of 2 modules accepted" in result.output
    assert "models.py" in result.output and "missing" in result.output


# ---------------------------------------------------------------------------
# spec subcommands
# ---------------------------------------------------------------------------


def test_spec_list_before_analyze(tmp_path: Path) -> None:
    runner = CliRunner()
    runner.invoke(main, ["init", str(tmp_path)])
    result = _run(tmp_path, ["spec", "list"])
    assert "No specs generated yet" in result.output


def test_spec_views_do_not_read_old_spec_files(tmp_path: Path) -> None:
    """`spec list/show/export` read the specs tables; the Markdown files are
    output only (tests/workflow/test_spec_views.py checks them with specs)."""
    project_root = _with_one_spec(tmp_path)
    assert "No specs generated yet" in _run(project_root, ["spec", "list"]).output
    shown = _run(project_root, ["spec", "show", "models.py"])
    assert shown.exit_code == 1 and "Spec not found" in shown.output
    export_dir = tmp_path / "exported"
    result = _run(project_root, ["spec", "export", str(export_dir)])
    assert result.exit_code == 0 and "No specs to export" in result.output


def test_reanalyze_drops_deleted_files(tmp_path: Path) -> None:
    from legacy_alchemy.store.progress import MigrationState

    project_root, src_dir = _analyzed(tmp_path)
    (src_dir / "service.py").unlink()
    _run(project_root, ["analyze", str(src_dir), "--force"])
    with MigrationState() as state:
        state.load(project_root / ".legacy-alchemy")
        assert set(state.modules) == {"models.py"}
