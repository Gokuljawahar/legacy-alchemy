"""Logic for `legacy-alchemy install` — integrates with Kiro IDE via MCP.

What this does
--------------
1. Locates (or creates) .kiro/settings/mcp.json in the target workspace.
2. Adds a 'legacy-alchemy' MCP server entry that runs the
   `legacy-alchemy-mcp` command from PATH (or, with --absolute-path, this
   environment's copy). Stops without writing if mcp.json cannot be parsed,
   and backs up any file it changes.
3. Creates .kiro/steering/legacy-alchemy.md so Kiro agents automatically
   know what tools are available without being told explicitly.
4. Prints a clear summary of what was written and how to use it.

The result: Kiro can call the la_* tools directly in any session inside the
workspace, and writes the specs itself with la_spec_context / la_spec_write.
"""

from __future__ import annotations

import datetime
import json
import shutil
import sys
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.panel import Panel
from rich.syntax import Syntax
from rich.text import Text

console = Console()

STEERING_CONTENT = """\
---
inclusion: auto
name: legacy-alchemy
description: Legacy Alchemy is available as an MCP server in this workspace. Use it to analyse legacy codebases and write Language-Agnostic Specs.
---

# Legacy Alchemy — MCP Tools

Legacy Alchemy parses code and builds a code graph in plain Python. It never
calls an LLM: **you write the specs**, from the context its tools return.

It parses legacy languages only: COBOL with copybooks and PowerBuilder today.
Python, Java and C# are not legacy languages; `la_analyze` lists Python files
under `not_a_legacy_language` and does not index them.

## Available tools

| Tool | What it does |
|------|-------------|
| `la_init` | Initialise a legacy-alchemy project (`directory`, `name`, `description`, `force`) |
| `la_analyze` | Parse the source into the code graph; unchanged files are not parsed again (`directory`, `source`, `force`) |
| `la_status` | The state of every module's spec as JSON (`directory`) |
| `la_spec_next` | Modules that still need a spec, dependencies first (`directory`, `limit`) |
| `la_spec_context` | The input `legacy-alchemy run` gives its Analyst for one module, and the JSON schema of the spec (`directory`, `relative_path`) |
| `la_spec_write` | Validate and save the spec you wrote as a draft; returns errors naming the field (`directory`, `relative_path`, `content`) |
| `la_spec_list` | The current spec of every module that has one (`directory`) |
| `la_spec_read` | One spec as Markdown, by module path (`directory`, `spec_name`) |
| `la_graph_stats` | Graph statistics — file count, languages, hubs (`directory`) |
| `la_graph_query` | Dependency query for a file (`directory`, `relative_path`, `direction`) |
| `la_graph_symbols` | Functions/classes/methods in a file with line ranges, callees and callers (`directory`, `relative_path`) |
| `la_read_source` | Read source lines or one symbol, to ground claims in code (`directory`, `relative_path`, `start_line`, `end_line`, `symbol`) |
| `la_search` | Find units by name, and specs by purpose or rule statement (`directory`, `query`, `limit`) |
| `la_graph_cypher` | Read-only Cypher over File/Symbol nodes and DEFINES/INCLUDES/CALLS edges (`directory`, `statement`, `params`) |

## Workflow

```
1. la_init       directory="/path/to/project"
2. la_analyze    directory="/path/to/project"  source="/path/to/legacy/src"
3. la_spec_next  directory="/path/to/project"
4. for each module in "next":
     la_spec_context  directory=...  relative_path=<module>
     write the spec yourself as JSON matching "output_schema"
     la_spec_write    directory=...  relative_path=<module>  content=<json>
     if "saved" is false, fix the listed errors and call la_spec_write again
5. repeat 3-4 until "remaining" is 0
```

Rules for writing specs:
- Only state what the input and source show. Read more with `la_read_source` if needed.
- Every rule cites lines of a file in the input, as path, start_line and end_line.
- Put anything unclear in "open_questions".
- A saved spec is a draft. `legacy-alchemy run` has it reviewed; the user approves it.

The `directory` argument is always the project root where `.legacy-alchemy/` lives.
"""  # noqa: E501


SERVER_NAME = "legacy-alchemy"
SERVER_COMMAND = "legacy-alchemy-mcp"


class InstallError(Exception):
    """Install stopped before changing any file."""


def absolute_server_command() -> tuple[str, list[str]]:
    """The server as an absolute command in the running environment.

    Returned as (command, args) so a path containing spaces stays one argument.
    """
    # 1. Next to the running interpreter (a venv's bin/ or Scripts/). The
    #    console script is legacy-alchemy-mcp.exe on Windows.
    bindir = Path(sys.executable).parent
    for name in (SERVER_COMMAND, f"{SERVER_COMMAND}.exe"):
        script = bindir / name
        if script.is_file():
            return str(script), []

    # 2. PATH lookup (shutil.which adds .exe on Windows)
    found = shutil.which(SERVER_COMMAND)
    if found:
        return found, []

    # 3. Fallback: run the module with this interpreter
    return sys.executable, ["-m", "legacy_alchemy.mcp_server"]


def _read_mcp_json(path: Path) -> dict[str, Any]:
    """Parse an existing mcp.json, or raise InstallError if it is unusable."""
    if not path.exists():
        return {}
    try:
        # Editors on Windows often save JSON with a byte order mark; drop it.
        data = json.loads(path.read_text(encoding="utf-8").removeprefix("\ufeff"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise InstallError(
            f"{path} is not valid JSON ({exc}). Fix or remove it, then run "
            "install again. Nothing was changed."
        ) from exc
    if not isinstance(data, dict) or not isinstance(data.get("mcpServers", {}), dict):
        raise InstallError(
            f'{path} must be a JSON object whose "mcpServers" is an object. '
            "Fix or remove it, then run install again. Nothing was changed."
        )
    return data


def _write_with_backup(path: Path, content: str) -> Path | None:
    """Write *content* to *path*; keep the old content first if it differs.

    Returns the backup path, or None when no backup was needed. The backup
    name does not end in the original suffix, so hosts that load every
    `*.md` or `*.json` in a folder do not pick it up.
    """
    backup: Path | None = None
    if path.exists():
        old = path.read_bytes()
        if old == content.encode("utf-8"):
            return None
        stamp = datetime.datetime.now(datetime.UTC).strftime("%Y%m%dT%H%M%S%fZ")
        backup = path.with_name(f"{path.name}.bak-{stamp}")
        backup.write_bytes(old)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="\n")
    return backup


def _resolve_workspace(workspace: str | None) -> Path:
    """Return the workspace root where .kiro/ will be created."""
    if workspace:
        return Path(workspace).resolve()
    # Walk up from cwd to find a .kiro or .git root
    cwd = Path.cwd()
    for parent in [cwd, *cwd.parents]:
        if (parent / ".kiro").exists() or (parent / ".git").exists():
            return parent
    return cwd


def _report_write(path: Path, ws: Path, backup: Path | None) -> None:
    console.print(f"  [green]✔[/]  Wrote [bold]{path.relative_to(ws)}[/]")
    if backup is not None:
        console.print(f"     [dim]previous content kept in {backup.relative_to(ws)}[/]")


def run_install(
    workspace: str | None, force: bool, absolute_path: bool = False
) -> None:
    ws = _resolve_workspace(workspace)
    kiro_dir = ws / ".kiro"
    mcp_json_path = kiro_dir / "settings" / "mcp.json"
    steering_path = kiro_dir / "steering" / "legacy-alchemy.md"

    # Read and check everything before writing anything (R4.2).
    existing = _read_mcp_json(mcp_json_path)

    if absolute_path:
        cmd, args = absolute_server_command()
    else:
        # A bare command on PATH keeps the file portable and committable (R4.5).
        cmd, args = SERVER_COMMAND, []

    console.print()
    console.print(f"  [dim]Workspace :[/] {ws}")
    console.print(f"  [dim]MCP server:[/] {' '.join([cmd, *args])}")
    console.print()
    if not absolute_path and shutil.which(SERVER_COMMAND) is None:
        console.print(
            f"  [yellow]⚠[/]  {SERVER_COMMAND} is not on PATH, so Kiro may not find "
            "it. Install with pipx or `uv tool install`, or rerun with "
            "--absolute-path to use this environment's copy."
        )

    # ------------------------------------------------------------------
    # 1.  .kiro/settings/mcp.json
    # ------------------------------------------------------------------
    servers: dict[str, Any] = existing.setdefault("mcpServers", {})

    if SERVER_NAME in servers and not force:
        console.print(
            "  [yellow]⚠[/]  [bold]legacy-alchemy[/] already in mcp.json — skipping "
            "(use --force to overwrite)"
        )
    else:
        servers[SERVER_NAME] = {
            "command": cmd,
            "args": args,
            "env": {},
            "disabled": False,
        }
        backup = _write_with_backup(
            mcp_json_path, json.dumps(existing, indent=2) + "\n"
        )
        _report_write(mcp_json_path, ws, backup)

    # ------------------------------------------------------------------
    # 2.  .kiro/steering/legacy-alchemy.md
    # ------------------------------------------------------------------
    if steering_path.exists() and not force:
        console.print(
            "  [yellow]⚠[/]  Steering file already exists — skipping (use --force to "
            "overwrite)"
        )
    else:
        backup = _write_with_backup(steering_path, STEERING_CONTENT)
        _report_write(steering_path, ws, backup)

    # ------------------------------------------------------------------
    # 3.  Summary panel
    # ------------------------------------------------------------------
    mcp_snippet = json.dumps(
        {"mcpServers": {"legacy-alchemy": servers.get("legacy-alchemy", {})}},
        indent=2,
    )

    console.print(
        Panel(
            Text.from_markup(
                "[bold green]Legacy Alchemy is now wired into Kiro.[/]\n\n"
                "[dim]MCP server    :[/] [cyan]legacy-alchemy[/]\n"
                f"[dim]Config file  :[/] {mcp_json_path.relative_to(ws)}\n"
                f"[dim]Steering file:[/] {steering_path.relative_to(ws)}\n\n"
                "[bold]Restart the MCP server[/] in Kiro (search [italic]MCP[/] in the "
                "command palette)\n"
                "then ask the agent:\n\n"
                '  [italic cyan]"Analyse the src/ folder with legacy-alchemy"[/]'
            ),
            title="[bold green]✔ Installed[/]",
            border_style="green",
        )
    )

    console.print()
    console.print("  MCP entry written:")
    console.print(Syntax(mcp_snippet, "json", theme="monokai", line_numbers=False))
    console.print()
