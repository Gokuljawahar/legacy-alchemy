"""`install` and `uninstall` for every coding agent (docs/kiro, prompt 02d)."""

from __future__ import annotations

import json
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner, Result

from legacy_alchemy import install
from legacy_alchemy.cli import main
from legacy_alchemy.install import load_agents

SKILL = ".agents/skills/legacy-alchemy/SKILL.md"
#: agent -> (MCP file, instructions), from the vendors' documentation
FILES = {
    "claude-code": (".mcp.json", ".claude/skills/legacy-alchemy/SKILL.md"),
    "codex": (".codex/config.toml", SKILL),
    "antigravity": (".agents/mcp_config.json", SKILL),
    "kiro": (".kiro/settings/mcp.json", ".kiro/steering/legacy-alchemy.md"),
    "cursor": (".cursor/mcp.json", SKILL),
    "copilot": (".mcp.json", ".github/skills/legacy-alchemy/SKILL.md"),
}
EVERY = pytest.mark.parametrize("agent", sorted(FILES))


def _run(runner: CliRunner, command: str, ws: Path, *args: str, **kw: Any) -> Result:
    return runner.invoke(main, [command, str(ws), *args], **kw)


def _ok(runner: CliRunner, command: str, ws: Path, *args: str, **kw: Any) -> Result:
    result = _run(runner, command, ws, *args, **kw)
    assert result.exit_code == 0, result.output
    return result


def _tree(ws: Path) -> dict[str, bytes]:
    return {
        p.relative_to(ws).as_posix(): p.read_bytes()
        for p in ws.rglob("*")
        if p.is_file()
    }


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _servers(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".toml":
        return dict(tomllib.loads(text)["mcp_servers"])
    return dict(json.loads(text)["mcpServers"])


@pytest.fixture(autouse=True)
def home(tmp_path_factory: pytest.TempPathFactory, monkeypatch: Any) -> Path:
    """An empty home folder, so this computer's own agents are not found."""
    folder = tmp_path_factory.mktemp("home")
    monkeypatch.setattr(Path, "home", lambda: folder)
    return folder


def _on_path(monkeypatch: pytest.MonkeyPatch, *commands: str) -> None:
    monkeypatch.setattr(
        install.shutil, "which", lambda name: name if name in commands else None
    )


def test_every_agent_is_covered_by_these_tests() -> None:
    assert set(load_agents()) == set(FILES)


@EVERY
def test_install_connects_the_server_and_gives_instructions(
    tmp_path: Path, runner: CliRunner, agent: str
) -> None:
    result = _ok(runner, "install", tmp_path, "--agent", agent)
    mcp_file, instructions = FILES[agent]
    assert set(_tree(tmp_path)) == {mcp_file, instructions}
    server = _servers(tmp_path / mcp_file)["legacy-alchemy"]
    assert (server["command"], server["args"]) == ("legacy-alchemy-mcp", [])
    text = (tmp_path / instructions).read_text(encoding="utf-8")
    assert text.startswith("---\n")
    assert "\nname: legacy-alchemy\ndescription: " in text
    assert "la_spec_write" in text
    assert load_agents()[agent].next_step in result.output


@EVERY
def test_installing_twice_changes_nothing(
    tmp_path: Path, runner: CliRunner, agent: str
) -> None:
    _ok(runner, "install", tmp_path, "--agent", agent)
    before = _tree(tmp_path)
    _ok(runner, "install", tmp_path, "--agent", agent, "--force")
    assert _tree(tmp_path) == before


@EVERY
def test_uninstall_leaves_an_empty_project_as_it_was(
    tmp_path: Path, runner: CliRunner, agent: str
) -> None:
    _ok(runner, "install", tmp_path, "--agent", agent)
    _ok(runner, "uninstall", tmp_path, "--agent", agent)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("agent", sorted(set(FILES) - {"codex"}))
def test_other_json_settings_survive(
    tmp_path: Path, runner: CliRunner, agent: str
) -> None:
    config = tmp_path / FILES[agent][0]
    original = {"note": "größe", "mcpServers": {"other": {"command": "x"}}}
    _write(config, json.dumps(original, ensure_ascii=False))
    _ok(runner, "install", tmp_path, "--agent", agent)
    assert set(_servers(config)) == {"other", "legacy-alchemy"}
    assert "größe" in config.read_text(encoding="utf-8")
    _ok(runner, "uninstall", tmp_path, "--agent", agent)
    assert json.loads(config.read_text(encoding="utf-8")) == original


CODEX = """\
# my settings
model = "some-model"  # keep this

[mcp_servers.other]
command = "x"
args = [
  "[not a table]",
]
"""


def test_other_toml_settings_and_comments_survive(
    tmp_path: Path, runner: CliRunner
) -> None:
    config = tmp_path / ".codex/config.toml"
    _write(config, CODEX)
    _ok(runner, "install", tmp_path, "--agent", "codex")
    assert config.read_text(encoding="utf-8").startswith(CODEX)
    assert set(_servers(config)) == {"other", "legacy-alchemy"}
    _ok(runner, "uninstall", tmp_path, "--agent", "codex")
    assert config.read_text(encoding="utf-8") == CODEX


def test_an_empty_toml_server_table_can_be_used_and_left(
    tmp_path: Path, runner: CliRunner
) -> None:
    config = tmp_path / ".codex/config.toml"
    _write(config, "[mcp_servers]\n")
    _ok(runner, "install", tmp_path, "--agent", "codex")
    assert set(_servers(config)) == {"legacy-alchemy"}
    _ok(runner, "uninstall", tmp_path, "--agent", "codex")
    assert config.read_text(encoding="utf-8") == "[mcp_servers]\n"


def test_a_changed_toml_entry_is_replaced_only_with_force(
    tmp_path: Path, runner: CliRunner
) -> None:
    config = tmp_path / ".codex/config.toml"
    before = (
        '[mcp_servers."legacy-alchemy"]\ncommand = "old"\n'
        '[mcp_servers.legacy-alchemy.env]\nA = "1"\n\n'
        "# about other\n[mcp_servers.other]\n"
        'command = "x"\n'
    )
    _write(config, before)
    result = _ok(runner, "install", tmp_path, "--agent", "codex")
    assert config.read_text(encoding="utf-8") == before
    assert "--force" in result.output

    _ok(runner, "install", tmp_path, "--agent", "codex", "--force")
    servers = _servers(config)
    assert servers["legacy-alchemy"] == {"command": "legacy-alchemy-mcp", "args": []}
    assert servers["other"] == {"command": "x"}
    assert "# about other\n[mcp_servers.other]" in config.read_text(encoding="utf-8")
    [backup] = config.parent.glob("config.toml.bak-*")
    assert backup.read_text(encoding="utf-8") == before


def test_a_toml_file_that_cannot_be_changed_safely_is_left_alone(
    tmp_path: Path, runner: CliRunner
) -> None:
    """An inline table cannot be extended by adding a table below it."""
    _write(tmp_path / ".codex/config.toml", 'mcp_servers = { a = { command = "x" } }\n')
    before = _tree(tmp_path)
    result = _run(runner, "install", tmp_path, "--agent", "codex")
    assert result.exit_code != 0
    assert "[mcp_servers.legacy-alchemy]" in result.output
    assert _tree(tmp_path) == before


@EVERY
def test_an_unreadable_file_stops_everything_before_the_first_write(
    tmp_path: Path, runner: CliRunner, agent: str
) -> None:
    _write(tmp_path / FILES[agent][0], "{not valid")
    before = _tree(tmp_path)
    everyone = [part for a in FILES for part in ("--agent", a)]
    for command in ("install", "uninstall"):
        result = _run(runner, command, tmp_path, *everyone, "--force")
        assert result.exit_code != 0
        assert "Nothing was changed" in result.output
        assert _tree(tmp_path) == before


def test_shared_instructions_stay_while_another_agent_needs_them(
    tmp_path: Path, runner: CliRunner
) -> None:
    _ok(runner, "install", tmp_path, "--agent", "codex", "--agent", "antigravity")
    _ok(runner, "uninstall", tmp_path, "--agent", "codex")
    assert set(_tree(tmp_path)) == {".agents/mcp_config.json", SKILL}
    _ok(runner, "uninstall", tmp_path, "--agent", "antigravity")
    assert list(tmp_path.iterdir()) == []


def test_a_shared_server_file_stays_while_another_agent_needs_it(
    tmp_path: Path, runner: CliRunner
) -> None:
    """Claude Code and Copilot read the same .mcp.json."""
    result = _ok(
        runner, "install", tmp_path, "--agent", "claude-code", "--agent", "copilot"
    )
    assert "shared with Claude Code" in result.output
    _ok(runner, "uninstall", tmp_path, "--agent", "claude-code")
    assert set(_tree(tmp_path)) == set(FILES["copilot"])
    _ok(runner, "uninstall", tmp_path, "--agent", "copilot")
    assert list(tmp_path.iterdir()) == []


def test_every_agent_together_and_back(tmp_path: Path, runner: CliRunner) -> None:
    everyone = [part for a in FILES for part in ("--agent", a)]
    _ok(runner, "install", tmp_path, *everyone)
    assert set(_tree(tmp_path)) == {name for files in FILES.values() for name in files}
    _ok(runner, "uninstall", tmp_path, "--yes")
    assert list(tmp_path.iterdir()) == []


def test_a_desktop_app_is_found_by_its_folder_in_the_home_folder(
    tmp_path: Path, runner: CliRunner, monkeypatch: pytest.MonkeyPatch, home: Path
) -> None:
    """Apps such as Kiro and Cursor often add no command to PATH."""
    _on_path(monkeypatch)
    (home / ".kiro").mkdir()
    (home / ".cursor").mkdir()
    _ok(runner, "install", tmp_path, "--yes")
    assert set(_tree(tmp_path)) == {*FILES["kiro"], *FILES["cursor"]}


def test_uninstall_keeps_instructions_the_user_changed(
    tmp_path: Path, runner: CliRunner
) -> None:
    _ok(runner, "install", tmp_path, "--agent", "codex")
    _write(tmp_path / SKILL, "mine")
    result = _ok(runner, "uninstall", tmp_path, "--agent", "codex")
    assert set(_tree(tmp_path)) == {SKILL}
    assert "changed by hand" in result.output

    _ok(runner, "uninstall", tmp_path, "--agent", "codex", "--force")
    [(name, content)] = _tree(tmp_path).items()
    assert name.startswith(f"{SKILL}.bak-") and content == b"mine"


def test_without_agent_the_installed_ones_are_found_and_the_user_is_asked(
    tmp_path: Path, runner: CliRunner, monkeypatch: pytest.MonkeyPatch
) -> None:
    _on_path(monkeypatch, "claude", "agy")
    result = _run(runner, "install", tmp_path, input="n\n")
    assert result.exit_code != 0
    assert "Claude Code" in result.output and "Antigravity" in result.output
    assert "Codex" not in result.output
    assert _tree(tmp_path) == {}

    _ok(runner, "install", tmp_path, input="y\n")
    assert set(_tree(tmp_path)) == {*FILES["claude-code"], *FILES["antigravity"]}

    _on_path(monkeypatch)  # uninstall looks at the project, not at PATH
    _ok(runner, "uninstall", tmp_path, "--yes")
    assert list(tmp_path.iterdir()) == []


def test_no_agent_found_names_the_ones_that_can_be_chosen(
    tmp_path: Path, runner: CliRunner, monkeypatch: pytest.MonkeyPatch
) -> None:
    _on_path(monkeypatch)
    result = _run(runner, "install", tmp_path)
    assert result.exit_code != 0
    assert all(agent in result.output for agent in FILES)


def test_an_unknown_agent_is_refused(tmp_path: Path, runner: CliRunner) -> None:
    result = _run(runner, "install", tmp_path, "--agent", "nobody")
    assert result.exit_code != 0
    assert all(agent in result.output for agent in FILES)


@EVERY
def test_dry_run_shows_the_files_and_writes_nothing(
    tmp_path: Path, runner: CliRunner, agent: str
) -> None:
    result = _ok(runner, "install", tmp_path, "--agent", agent, "--dry-run")
    assert all(name in result.output for name in FILES[agent])
    assert _tree(tmp_path) == {}

    _ok(runner, "install", tmp_path, "--agent", agent)
    before = _tree(tmp_path)
    _ok(runner, "uninstall", tmp_path, "--agent", agent, "--dry-run")
    assert _tree(tmp_path) == before


def test_uninstall_with_nothing_installed_says_so(
    tmp_path: Path, runner: CliRunner
) -> None:
    result = _ok(runner, "uninstall", tmp_path)
    assert "Nothing to do" in result.output


def test_a_folder_that_leads_outside_the_project_is_refused(
    tmp_path: Path, runner: CliRunner
) -> None:
    project, outside = tmp_path / "project", tmp_path / "outside"
    project.mkdir()
    outside.mkdir()
    link = project / ".codex"
    if sys.platform == "win32":  # a junction needs no special rights
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(outside)],
            check=True,
            capture_output=True,
        )
    else:
        link.symlink_to(outside, target_is_directory=True)
    result = _run(runner, "install", project, "--agent", "codex")
    assert result.exit_code != 0
    assert list(outside.iterdir()) == []


@pytest.mark.parametrize("command", ["install", "uninstall"])
def test_help_names_every_agent(runner: CliRunner, command: str) -> None:
    text = " ".join(runner.invoke(main, [command, "--help"]).output.split())
    assert all(agent in text for agent in load_agents())
