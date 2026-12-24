"""Surface snapshots: CLI help for every command, and the MCP tool list.

These are characterization tests. They fail whenever a command, option, help
text, MCP tool name, description or input schema changes. Changing the surface
on purpose means updating the snapshot in the same commit:

    UPDATE_SNAPSHOTS=1 pytest tests/test_snapshots.py

then reviewing the snapshot diff.
"""

from __future__ import annotations

import asyncio
import difflib
import json
import os
from pathlib import Path
from typing import Any

import click
import pytest
from click.testing import CliRunner

from legacy_alchemy.cli import main

SNAP_DIR = Path(__file__).parent / "snapshots"
HELP_SNAPSHOT = SNAP_DIR / "cli_help.txt"
MCP_SNAPSHOT = SNAP_DIR / "mcp_tools.json"


def _check_snapshot(path: Path, actual: str) -> None:
    if os.environ.get("UPDATE_SNAPSHOTS"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(actual, encoding="utf-8", newline="\n")
        return
    assert path.exists(), (
        f"Missing snapshot {path.name}. Create it with "
        "UPDATE_SNAPSHOTS=1 pytest tests/test_snapshots.py"
    )
    expected = path.read_text(encoding="utf-8")
    if expected != actual:
        diff = "\n".join(
            difflib.unified_diff(
                expected.splitlines(),
                actual.splitlines(),
                fromfile=f"snapshot/{path.name}",
                tofile="actual",
                lineterm="",
            )
        )
        pytest.fail(
            f"{path.name} differs from the committed snapshot.\n"
            "If this change is intended, run "
            "UPDATE_SNAPSHOTS=1 pytest tests/test_snapshots.py and commit the "
            f"updated snapshot.\n\n{diff}"
        )


def _command_paths(
    cmd: click.Command, prefix: tuple[str, ...] = ()
) -> list[tuple[str, ...]]:
    """Every command path under *cmd*, groups first, in sorted order."""
    paths = [prefix]
    if isinstance(cmd, click.Group):
        for name in sorted(cmd.commands):
            paths += _command_paths(cmd.commands[name], (*prefix, name))
    return paths


def test_help_snapshot_covers_every_command(runner: CliRunner) -> None:
    chunks: list[str] = []
    for path in _command_paths(main):
        result = runner.invoke(main, [*path, "--help"])
        assert result.exit_code == 0, (path, result.output)
        title = " ".join(("legacy-alchemy", *path))
        chunks.append(f"=== {title}\n{result.output.rstrip()}\n")
    version = runner.invoke(main, ["--version"])
    chunks.append(f"=== legacy-alchemy --version\n{version.output.rstrip()}\n")
    _check_snapshot(HELP_SNAPSHOT, "\n".join(chunks))


def test_expected_top_level_commands_exist() -> None:
    """Requirement R8.1: these commands must keep working. `ask` was removed
    by prompt 02; the session replaces it (prompt 07)."""
    assert {
        "init",
        "info",
        "index",
        "analyze",
        "status",
        "spec",
        "search",
        "install",
    } <= set(main.commands)
    assert "ask" not in main.commands


def test_greet_is_gone() -> None:
    assert "greet" not in main.commands


def _without_schema_titles(schema: Any, in_properties: bool = False) -> Any:
    """Drop the JSON Schema `title` keyword, keeping properties named "title".

    Pydantic derives each title from the parameter name ("directory" becomes
    "Directory"), so it carries no information. mcp 2.0 to 2.3 emit it and 2.4
    does not; the snapshot should not depend on that.
    """
    if isinstance(schema, dict):
        return {
            key: _without_schema_titles(value, in_properties=key == "properties")
            for key, value in schema.items()
            if in_properties or key != "title"
        }
    if isinstance(schema, list):
        return [_without_schema_titles(item) for item in schema]
    return schema


def test_schema_title_stripping_keeps_a_property_named_title() -> None:
    schema = {
        "title": "fArguments",
        "properties": {"title": {"title": "Title", "type": "string"}},
    }
    assert _without_schema_titles(schema) == {
        "properties": {"title": {"type": "string"}}
    }


def _mcp_tools_snapshot() -> str:
    from legacy_alchemy.mcp_server import mcp

    listed: Any = asyncio.run(mcp.list_tools())
    tools = listed if isinstance(listed, list) else listed.tools
    rows = []
    for tool in tools:
        data = tool.model_dump() if hasattr(tool, "model_dump") else dict(tool)
        rows.append(
            {
                "name": data["name"],
                "description": data.get("description"),
                "input_schema": _without_schema_titles(
                    data.get("input_schema") or data.get("inputSchema")
                ),
            }
        )
    rows.sort(key=lambda r: r["name"])
    return json.dumps(rows, indent=1, sort_keys=True, ensure_ascii=False) + "\n"


def test_mcp_tool_surface_snapshot() -> None:
    _check_snapshot(MCP_SNAPSHOT, _mcp_tools_snapshot())


def test_mcp_tools_all_prefixed() -> None:
    names = [r["name"] for r in json.loads(_mcp_tools_snapshot())]
    assert names and all(n.startswith("la_") for n in names)
