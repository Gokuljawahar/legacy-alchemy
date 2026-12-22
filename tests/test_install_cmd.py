"""Characterization tests for `legacy-alchemy install`."""

from __future__ import annotations

import json
from pathlib import Path

from click.testing import CliRunner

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


def test_install_replaces_unparseable_mcp_json(
    tmp_path: Path, runner: CliRunner
) -> None:
    """QUIRK: invalid JSON is discarded silently, not backed up."""
    mcp_json, _ = _paths(tmp_path)
    mcp_json.parent.mkdir(parents=True)
    mcp_json.write_text("{not json", encoding="utf-8", newline="\n")
    runner.invoke(main, ["install", str(tmp_path)])
    assert (
        "legacy-alchemy"
        in json.loads(mcp_json.read_text(encoding="utf-8"))["mcpServers"]
    )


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
