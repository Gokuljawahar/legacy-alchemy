"""`legacy-alchemy install` and `uninstall`: connect coding agents to a project.

Each agent gets an entry for our MCP server in its project configuration, and
instructions that tell it how to use the `la_` tools. What differs between
agents is data, in `resources/agents.toml`.

Changes are planned before anything is written: every file is read and checked
first, so one unusable file leaves the whole project as it was.
"""

from __future__ import annotations

import datetime
import json
import re
import shutil
import sys
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import click
from rich.console import Console

console = Console()

RESOURCES = Path(__file__).parent / "resources"
SERVER_NAME = "legacy-alchemy"
SERVER_COMMAND = "legacy-alchemy-mcp"


class InstallError(Exception):
    """Install or uninstall stopped; the message says what was changed."""


@dataclass(frozen=True)
class Agent:
    """One table of `resources/agents.toml`; the fields are explained there."""

    label: str
    commands: Sequence[str]
    home_folder: str
    mcp_file: str
    instructions_file: str
    next_step: str
    entry: Mapping[str, Any] = field(default_factory=dict)
    front_matter: str = ""


@dataclass(frozen=True)
class Step:
    """What happens to one file. `content` None deletes it."""

    agent: str
    path: Path
    action: str  # create, change, remove or keep
    content: str | None = None
    why: str = ""
    backup: bool = True


def load_agents() -> dict[str, Agent]:
    text = (RESOURCES / "agents.toml").read_text(encoding="utf-8")
    return {name: Agent(**values) for name, values in tomllib.loads(text).items()}


def _is_installed(agent: Agent) -> bool:
    return (Path.home() / agent.home_folder).is_dir() or any(
        shutil.which(command) for command in agent.commands
    )


def instructions(agent: Agent) -> str:
    text = (RESOURCES / "instructions.md").read_text(encoding="utf-8")
    if agent.front_matter:
        text = text.replace("---\n", f"---\n{agent.front_matter}\n", 1)
    return text


def absolute_server_command() -> tuple[str, list[str]]:
    """The server as an absolute command in the running environment.

    Returned as (command, args) so a path containing spaces stays one argument.
    """
    # The console script is legacy-alchemy-mcp.exe on Windows.
    bindir = Path(sys.executable).parent
    for name in (SERVER_COMMAND, f"{SERVER_COMMAND}.exe"):
        script = bindir / name
        if script.is_file():
            return str(script), []
    found = shutil.which(SERVER_COMMAND)
    if found:
        return found, []
    return sys.executable, ["-m", "legacy_alchemy.mcp_server"]


# ---------------------------------------------------------------------------
# The agent's MCP configuration, JSON or TOML
# ---------------------------------------------------------------------------


def _servers_key(path: Path) -> str:
    return "mcp_servers" if path.suffix == ".toml" else "mcpServers"


def _read(path: Path) -> str:
    # Editors on Windows often save a byte order mark; no parser accepts it.
    try:
        return path.read_text(encoding="utf-8").removeprefix("\ufeff")
    except FileNotFoundError:
        return ""
    except (OSError, UnicodeDecodeError) as exc:
        raise InstallError(f"Cannot read {path} ({exc}). Nothing was changed.") from exc


def _parse(path: Path, text: str) -> dict[str, Any]:
    toml = path.suffix == ".toml"
    try:
        data = tomllib.loads(text) if toml else json.loads(text.strip() or "{}")
    except ValueError as exc:
        raise InstallError(
            f"{path} is not valid {'TOML' if toml else 'JSON'} ({exc}). Fix or "
            "remove it, then try again. Nothing was changed."
        ) from exc
    key = _servers_key(path)
    if not isinstance(data, dict) or not isinstance(data.get(key, {}), dict):
        raise InstallError(
            f'"{key}" in {path} must be an object. Fix or remove the file, then '
            "try again. Nothing was changed."
        )
    return data


def _with_server(path: Path, text: str, entry: Mapping[str, Any] | None) -> str | None:
    """*text* with our server set to *entry*, or without it when None.

    Returns None when nothing is left in the file.
    """
    data = _parse(path, text)
    key = _servers_key(path)
    servers = {k: v for k, v in data.get(key, {}).items() if k != SERVER_NAME}
    if entry is not None:
        servers[SERVER_NAME] = dict(entry)
    wanted = {**data, key: servers}
    if not servers:
        del wanted[key]
    if path.suffix != ".toml":
        return (
            json.dumps(wanted, indent=2, ensure_ascii=False) + "\n" if wanted else None
        )

    # The standard library reads TOML but does not write it. Only our own table
    # is edited as text, so comments survive, and the result is parsed again to
    # prove that nothing else changed.
    kept = _without_our_table(text).rstrip()
    block = ""
    if entry is not None:
        # A JSON string or list of strings is also valid TOML.
        lines = [f"{k} = {json.dumps(v, ensure_ascii=False)}" for k, v in entry.items()]
        block = "\n".join([f"[{key}.{SERVER_NAME}]", *lines])
    new = "\n\n".join(part for part in (kept, block) if part)
    try:
        result = tomllib.loads(new)
    except tomllib.TOMLDecodeError:
        result = {}
    if not result.get(key):
        result.pop(key, None)  # an empty [mcp_servers] means the same as none
    if result != wanted:
        todo = (
            f"Add this yourself:\n\n{block}" if block else "Remove our entry yourself."
        )
        raise InstallError(
            f"{path} lists its MCP servers in a way that cannot be edited safely. "
            f"Nothing was changed. {todo}"
        )
    return new + "\n" if new else None


_OUR_TABLE = re.compile(
    rf"""\s*\[\s*["']?mcp_servers["']?\s*\.\s*["']?{SERVER_NAME}["']?\s*[.\]]"""
)


def _without_our_table(text: str) -> str:
    out: list[str] = []
    # Comments after our last setting belong to the table that follows.
    trailing: list[str] = []
    ours = False
    for line in text.splitlines(keepends=True):
        content = line.strip()
        if content.startswith("["):
            out += trailing
            trailing = []
            ours = _OUR_TABLE.match(line) is not None
        if not ours:
            out.append(line)
        elif not content or content.startswith("#"):
            trailing.append(line)
        else:
            trailing.clear()
    return "".join(out + trailing)


# ---------------------------------------------------------------------------
# Plan, then write
# ---------------------------------------------------------------------------


def _inside(ws: Path, name: str) -> Path:
    path = ws / name
    if not path.resolve().is_relative_to(ws.resolve()):
        raise InstallError(
            f"{path} leads to a place outside the project. Nothing was changed."
        )
    return path


def _has_server(ws: Path, agent: Agent) -> bool:
    path = _inside(ws, agent.mcp_file)
    return SERVER_NAME in _parse(path, _read(path)).get(_servers_key(path), {})


def _shared(steps: Sequence[Step], path: Path) -> str:
    """Why a file that an earlier agent already takes care of is kept."""
    return next((f"shared with {s.agent}" for s in steps if s.path == path), "")


def plan_install(
    ws: Path, agents: Sequence[Agent], server: Mapping[str, Any], force: bool
) -> list[Step]:
    steps: list[Step] = []
    for agent in agents:
        path = _inside(ws, agent.mcp_file)
        text = _read(path)
        entry = {**server, **agent.entry}
        current = _parse(path, text).get(_servers_key(path), {}).get(SERVER_NAME)
        if why := _shared(steps, path):
            steps.append(Step(agent.label, path, "keep", why=why))
        elif current == entry:
            steps.append(Step(agent.label, path, "keep", why="already connected"))
        elif current is not None and not force:
            why = "already connected with other settings; --force replaces them"
            steps.append(Step(agent.label, path, "keep", why=why))
        else:
            action = "change" if path.exists() else "create"
            new = _with_server(path, text, entry)
            steps.append(Step(agent.label, path, action, new))

        path = _inside(ws, agent.instructions_file)
        wanted = instructions(agent)
        if why := _shared(steps, path):
            steps.append(Step(agent.label, path, "keep", why=why))
        elif not path.exists():
            steps.append(Step(agent.label, path, "create", wanted))
        elif _read(path) == wanted:
            steps.append(Step(agent.label, path, "keep", why="up to date"))
        elif force:
            steps.append(Step(agent.label, path, "change", wanted))
        else:
            why = "changed by hand or from another version; --force replaces it"
            steps.append(Step(agent.label, path, "keep", why=why))
    return steps


def plan_uninstall(ws: Path, agents: Sequence[Agent], force: bool) -> list[Step]:
    steps: list[Step] = []
    # Agents share files, so one is connected only when it has both of its own.
    staying = [
        a
        for a in load_agents().values()
        if a not in agents
        and _has_server(ws, a)
        and _inside(ws, a.instructions_file).exists()
    ]

    def still_used(name: str) -> str:
        users = [a.label for a in staying if name in (a.mcp_file, a.instructions_file)]
        return f"still used by {', '.join(users)}" if users else ""

    for agent in agents:
        path = _inside(ws, agent.mcp_file)
        if _has_server(ws, agent) and not _shared(steps, path):
            if why := still_used(agent.mcp_file):
                steps.append(Step(agent.label, path, "keep", why=why))
            else:
                new = _with_server(path, _read(path), None)
                action = "remove" if new is None else "change"
                backup = new is not None
                steps.append(Step(agent.label, path, action, new, backup=backup))

        path = _inside(ws, agent.instructions_file)
        if not path.exists() or _shared(steps, path):
            continue
        edited = _read(path) != instructions(agent)
        if why := still_used(agent.instructions_file):
            steps.append(Step(agent.label, path, "keep", why=why))
        elif edited and not force:
            why = "changed by hand or from another version; --force removes it"
            steps.append(Step(agent.label, path, "keep", why=why))
        else:
            steps.append(Step(agent.label, path, "remove", backup=edited))
    return steps


def _apply(ws: Path, step: Step) -> Path | None:
    """Do one step. Returns the backup of the old content, if one was made."""
    path, backup = step.path, None
    if step.backup and path.exists():
        # The name does not end in .md or .json, so no agent loads the backup.
        stamp = datetime.datetime.now(datetime.UTC).strftime("%Y%m%dT%H%M%S%fZ")
        backup = path.with_name(f"{path.name}.bak-{stamp}")
        shutil.copyfile(path, backup)
    if step.content is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(step.content, encoding="utf-8", newline="\n")
        return backup
    path.unlink()
    for folder in path.parents:
        if folder == ws or any(folder.iterdir()):
            break
        folder.rmdir()
    return backup


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def _say(text: str = "") -> None:
    # Paths may contain [brackets], which Rich would read as markup.
    console.print(text, markup=False, highlight=False, soft_wrap=True)


def _project(workspace: Path | None) -> Path:
    if workspace:
        return workspace.resolve()
    cwd = Path.cwd()
    for parent in [cwd, *cwd.parents]:
        if (parent / ".kiro").exists() or (parent / ".git").exists():
            return parent
    return cwd


def _choose(names: Sequence[str], found: Sequence[Agent]) -> list[Agent]:
    agents = load_agents()
    known = ", ".join(agents)
    unknown = [n for n in names if n not in agents]
    if unknown:
        raise InstallError(f"Unknown agent: {', '.join(unknown)}. Known: {known}.")
    if names:
        return [agents[n] for n in dict.fromkeys(names)]
    if not found:
        raise InstallError(f"No coding agent found. Name one with --agent: {known}.")
    return list(found)


def _carry_out(ws: Path, steps: Sequence[Step], ask: bool, dry_run: bool) -> bool:
    """Show the steps, ask if needed, and do them. False: nothing was written."""
    _say(f"\n  Project  {ws}\n")
    for i, step in enumerate(steps):
        if i == 0 or steps[i - 1].agent != step.agent:
            _say(f"  {step.agent}")
        why = f"  ({step.why})" if step.why else ""
        _say(f"    {step.action:<7} {step.path.relative_to(ws).as_posix()}{why}")
    todo = [s for s in steps if s.action != "keep"]
    if not todo:
        _say("  Nothing to do.\n")
        return False
    _say()
    if dry_run:
        _say("  Dry run: nothing was written.\n")
        return False
    if ask:
        click.confirm("  Make these changes?", abort=True)
        _say()
    done: list[str] = []
    for step in todo:
        name = step.path.relative_to(ws).as_posix()
        try:
            backup = _apply(ws, step)
        except OSError as exc:
            raise InstallError(
                f"Cannot {step.action} {name}: {exc}. "
                f"Already done: {', '.join(done) or 'nothing'}."
            ) from exc
        done.append(name)
        if backup is not None:
            _say(f"  The old {name} is kept as {backup.name}")
    return True


def run_install(
    workspace: Path | None,
    names: Sequence[str] = (),
    *,
    force: bool = False,
    absolute_path: bool = False,
    dry_run: bool = False,
    yes: bool = False,
) -> None:
    ws = _project(workspace)
    installed = [a for a in load_agents().values() if _is_installed(a)]
    agents = _choose(names, installed)
    # A bare command keeps the files portable, so they can be committed.
    command, args = absolute_server_command() if absolute_path else (SERVER_COMMAND, [])
    steps = plan_install(ws, agents, {"command": command, "args": args}, force)
    if not absolute_path and shutil.which(SERVER_COMMAND) is None:
        _say(
            f"\n  {SERVER_COMMAND} is not on PATH, so agents may not find it. "
            "Install Legacy Alchemy with `uv tool install` or pipx, or use "
            "--absolute-path."
        )
    if _carry_out(ws, steps, ask=not names and not yes, dry_run=dry_run):
        _say("  Connected. Next:")
        for agent in agents:
            _say(f"    {agent.label}: {agent.next_step}")
        _say('\n  Then ask: "Write the legacy-alchemy specs for this project."\n')


def run_uninstall(
    workspace: Path | None,
    names: Sequence[str] = (),
    *,
    force: bool = False,
    dry_run: bool = False,
    yes: bool = False,
) -> None:
    ws = _project(workspace)
    agents = _choose(names, list(load_agents().values()))
    steps = plan_uninstall(ws, agents, force)
    if _carry_out(ws, steps, ask=not names and not yes, dry_run=dry_run):
        _say("  Removed. The index and specs in .legacy-alchemy/ are still there.\n")
