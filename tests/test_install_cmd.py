"""Characterization tests for `legacy-alchemy install`."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from legacy_alchemy import install
from legacy_alchemy.cli import main
from legacy_alchemy.install import STEERING_CONTENT


def _paths(ws: Path) -> tuple[Path, Path]:
    return (
        ws / ".kiro" / "settings" / "mcp.json",
        ws / ".kiro" / "steering" / "legacy-alchemy.md",
    )


def test_install_writes_mcp_json_and_steering(
    tmp_path: Path, runner: CliRunner
) -> None:
    result = runner.invoke(main, ["install", str(tmp_path)])
    assert result.exit_code == 0, result.output
    mcp_json, steering = _paths(tmp_path)
    config = json.loads(mcp_json.read_text(encoding="utf-8"))
    server = config["mcpServers"]["legacy-alchemy"]
    assert server["disabled"] is False
    assert server["env"] == {}
    assert "legacy-alchemy-mcp" in server["command"] or "mcp_server" in " ".join(
        server["args"]
    )
    assert steering.read_text(encoding="utf-8") == STEERING_CONTENT


def test_install_second_run_skips_without_force(
    tmp_path: Path, runner: CliRunner
) -> None:
    runner.invoke(main, ["install", str(tmp_path)])
    mcp_json, steering = _paths(tmp_path)
    steering.write_text("edited by hand", encoding="utf-8", newline="\n")
    result = runner.invoke(main, ["install", str(tmp_path)])
    assert "already in mcp.json" in result.output
    assert "Steering file already exists" in result.output
    assert steering.read_text(encoding="utf-8") == "edited by hand"


def test_install_force_overwrites(tmp_path: Path, runner: CliRunner) -> None:
    runner.invoke(main, ["install", str(tmp_path)])
    _, steering = _paths(tmp_path)
    steering.write_text("edited by hand", encoding="utf-8", newline="\n")
    runner.invoke(main, ["install", str(tmp_path), "--force"])
    assert steering.read_text(encoding="utf-8") == STEERING_CONTENT


def test_install_preserves_other_servers(tmp_path: Path, runner: CliRunner) -> None:
    mcp_json, _ = _paths(tmp_path)
    mcp_json.parent.mkdir(parents=True)
    mcp_json.write_text(
        json.dumps({"mcpServers": {"other": {"command": "x"}}}),
        encoding="utf-8",
        newline="\n",
    )
    runner.invoke(main, ["install", str(tmp_path)])
    servers = json.loads(mcp_json.read_text(encoding="utf-8"))["mcpServers"]
    assert servers["other"] == {"command": "x"}
    assert "legacy-alchemy" in servers


@pytest.mark.parametrize(
    "content",
    ["{not json", "[1, 2]", '{"mcpServers": []}', "\ufeff{bad"],
    ids=["invalid", "not-an-object", "servers-not-an-object", "bom-invalid"],
)
def test_install_refuses_unusable_mcp_json_and_changes_nothing(
    tmp_path: Path, runner: CliRunner, content: str
) -> None:
    """R4.2: a configuration file that cannot be used is never overwritten."""
    mcp_json, steering = _paths(tmp_path)
    mcp_json.parent.mkdir(parents=True)
    mcp_json.write_text(content, encoding="utf-8", newline="\n")
    before = sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*"))

    result = runner.invoke(main, ["install", str(tmp_path), "--force"])

    assert result.exit_code != 0
    assert "mcp.json" in result.output
    assert mcp_json.read_text(encoding="utf-8") == content
    assert not steering.exists()
    assert sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*")) == before


def test_install_backs_up_a_file_before_changing_it(
    tmp_path: Path, runner: CliRunner
) -> None:
    """R4.1: the previous content of every changed file is kept."""
    mcp_json, steering = _paths(tmp_path)
    mcp_json.parent.mkdir(parents=True)
    original = json.dumps({"mcpServers": {"other": {"command": "x"}}})
    mcp_json.write_text(original, encoding="utf-8", newline="\n")
    steering.parent.mkdir(parents=True)
    steering.write_text("edited by hand", encoding="utf-8", newline="\n")

    runner.invoke(main, ["install", str(tmp_path), "--force"])

    backups = sorted(mcp_json.parent.glob("mcp.json.bak*"))
    assert [b.read_text(encoding="utf-8") for b in backups] == [original]
    steering_backups = sorted(steering.parent.glob("legacy-alchemy.md.bak*"))
    assert [b.read_text(encoding="utf-8") for b in steering_backups] == [
        "edited by hand"
    ]
    # A backup is a file the host must not pick up as a second steering doc.
    assert all(not b.name.endswith(".md") for b in steering_backups)


def test_install_makes_no_backup_of_a_new_or_unchanged_file(
    tmp_path: Path, runner: CliRunner
) -> None:
    runner.invoke(main, ["install", str(tmp_path)])
    runner.invoke(main, ["install", str(tmp_path), "--force"])
    assert list(tmp_path.rglob("*.bak*")) == []


def test_install_writes_a_portable_command_by_default(
    tmp_path: Path, runner: CliRunner
) -> None:
    """R4.5: no absolute virtual-environment path, so the file can be committed."""
    runner.invoke(main, ["install", str(tmp_path)])
    mcp_json, _ = _paths(tmp_path)
    server = json.loads(mcp_json.read_text(encoding="utf-8"))["mcpServers"][
        "legacy-alchemy"
    ]
    assert server["command"] == "legacy-alchemy-mcp"
    assert server["args"] == []
    assert sys.prefix not in mcp_json.read_text(encoding="utf-8")


def test_install_warns_when_the_command_is_not_on_path(
    tmp_path: Path, runner: CliRunner, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(install.shutil, "which", lambda name: None)
    result = runner.invoke(main, ["install", str(tmp_path)])
    assert result.exit_code == 0
    assert "not on PATH" in result.output
    assert "--absolute-path" in result.output


def test_absolute_path_finds_the_windows_exe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bindir = tmp_path / "My Env" / "Scripts"
    bindir.mkdir(parents=True)
    (bindir / "legacy-alchemy-mcp.exe").write_bytes(b"")
    monkeypatch.setattr(install.sys, "executable", str(bindir / "python.exe"))
    assert install.absolute_server_command() == (
        str(bindir / "legacy-alchemy-mcp.exe"),
        [],
    )


def test_absolute_path_keeps_an_interpreter_path_with_spaces_whole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    python = tmp_path / "Program Files" / "Python" / "python.exe"
    python.parent.mkdir(parents=True)
    monkeypatch.setattr(install.sys, "executable", str(python))
    monkeypatch.setattr(install.shutil, "which", lambda name: None)
    assert install.absolute_server_command() == (
        str(python),
        ["-m", "legacy_alchemy.mcp_server"],
    )


def test_install_absolute_path_option_writes_the_found_command(
    tmp_path: Path, runner: CliRunner, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        install,
        "absolute_server_command",
        lambda: ("C:\\My Env\\python.exe", ["-m", "legacy_alchemy.mcp_server"]),
    )
    runner.invoke(main, ["install", str(tmp_path), "--absolute-path"])
    mcp_json, _ = _paths(tmp_path)
    server = json.loads(mcp_json.read_text(encoding="utf-8"))["mcpServers"][
        "legacy-alchemy"
    ]
    assert server["command"] == "C:\\My Env\\python.exe"
    assert server["args"] == ["-m", "legacy_alchemy.mcp_server"]


def test_repo_mcp_json_has_no_machine_specific_path() -> None:
    repo_mcp = Path(__file__).parents[1] / ".kiro" / "settings" / "mcp.json"
    server = json.loads(repo_mcp.read_text(encoding="utf-8"))["mcpServers"][
        "legacy-alchemy"
    ]
    assert server["command"] == "legacy-alchemy-mcp"


def test_steering_text_matches_repo_steering_file() -> None:
    """The packaged text and `.kiro/steering/legacy-alchemy.md` are two copies
    of one document (a drift risk noted in the Phase 1 analysis; T18 removes
    the duplicate). Today they must at least agree on the tool table."""
    repo_copy = Path(__file__).parents[1] / ".kiro" / "steering" / "legacy-alchemy.md"
    if not repo_copy.exists():
        return
    for tool in ("la_init", "la_analyze", "la_status", "la_graph_query"):
        assert tool in STEERING_CONTENT
        assert tool in repo_copy.read_text(encoding="utf-8")
