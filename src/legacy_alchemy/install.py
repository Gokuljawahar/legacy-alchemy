"""Logic for `legacy-alchemy install` — integrates with Kiro IDE via MCP.

What this does
--------------
1. Locates (or creates) .kiro/settings/mcp.json in the target workspace.
2. Adds a 'legacy-alchemy' MCP server entry pointing at the installed
   `legacy-alchemy-mcp` script in the active Python environment.
3. Creates .kiro/steering/legacy-alchemy.md so Kiro agents automatically
   know what tools are available without being told explicitly.
4. Prints a clear summary of what was written and how to use it.

The result: Kiro can call la_init, la_analyze, la_status, la_spec_list,
la_spec_read, la_graph_stats, and la_graph_query directly in any session
inside the workspace.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import click
from rich.console import Console
from rich.panel import Panel
from rich.syntax import Syntax
from rich.text import Text

console = Console()

STEERING_CONTENT = """\
---
inclusion: auto
name: legacy-alchemy
description: Legacy Alchemy is available as an MCP server in this workspace. Use it to analyse legacy codebases and generate Language-Agnostic Specs.
---

# Legacy Alchemy — MCP Tools

Legacy Alchemy is installed in this workspace. You can call its tools directly.

## Available tools

| Tool | What it does |
|------|-------------|
| `la_init` | Initialise a legacy-alchemy project (`directory`, `name`, `description`, `force`) |
| `la_analyze` | Run the full pipeline — Scan → Graph → Archaeologist → Logic Miner → Spec Writer (`directory`, `source`, `force`) |
| `la_status` | Return migration progress as JSON (`directory`) |
| `la_spec_list` | List all generated spec files (`directory`) |
| `la_spec_read` | Read a spec by name (`directory`, `spec_name`) |
| `la_graph_stats` | Graph statistics — file count, languages, hubs (`directory`) |
| `la_graph_query` | Dependency query for a file (`directory`, `relative_path`, `direction`) |
| `la_graph_symbols` | Functions/classes/methods in a file with line ranges, callees and callers (`directory`, `relative_path`) |
| `la_read_source` | Read source lines or one symbol, to ground claims in code (`directory`, `relative_path`, `start_line`, `end_line`, `symbol`) |
| `la_graph_cypher` | Read-only Cypher over File/Symbol nodes and IMPORTS/DEFINES/CALLS edges (`directory`, `statement`, `params`) |

## Typical workflow

```
1. la_init      directory="/path/to/project"
2. la_analyze   directory="/path/to/project"  source="/path/to/legacy/src"
3. la_status    directory="/path/to/project"
4. la_spec_list directory="/path/to/project"
5. la_spec_read directory="/path/to/project"  spec_name="<name from list>"
```

The `directory` argument is always the project root where `.legacy-alchemy/` lives.
"""


def _find_mcp_script() -> str:
    """Return the absolute path to the legacy-alchemy-mcp script."""
    # 1. Same directory as the current Python interpreter (venv)
    script = Path(sys.executable).parent / "legacy-alchemy-mcp"
    if script.exists():
        return str(script)

    # 2. PATH lookup
    found = shutil.which("legacy-alchemy-mcp")
    if found:
        return found

    # 3. Fallback: use `python -m legacy_alchemy.mcp_server`
    return f"{sys.executable} -m legacy_alchemy.mcp_server"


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


def run_install(workspace: str | None, force: bool) -> None:
    ws = _resolve_workspace(workspace)
    kiro_dir      = ws / ".kiro"
    settings_dir  = kiro_dir / "settings"
    steering_dir  = kiro_dir / "steering"
    mcp_json_path = settings_dir / "mcp.json"
    steering_path = steering_dir / "legacy-alchemy.md"

    mcp_script = _find_mcp_script()

    console.print()
    console.print(f"  [dim]Workspace :[/] {ws}")
    console.print(f"  [dim]MCP script:[/] {mcp_script}")
    console.print()

    # ------------------------------------------------------------------
    # 1.  .kiro/settings/mcp.json
    # ------------------------------------------------------------------
    settings_dir.mkdir(parents=True, exist_ok=True)

    existing: dict = {}
    if mcp_json_path.exists():
        try:
            existing = json.loads(mcp_json_path.read_text())
        except json.JSONDecodeError:
            existing = {}

    servers: dict = existing.setdefault("mcpServers", {})

    if "legacy-alchemy" in servers and not force:
        console.print("  [yellow]⚠[/]  [bold]legacy-alchemy[/] already in mcp.json — skipping (use --force to overwrite)")
    else:
        # Build the command: split if it's a python -m invocation
        parts = mcp_script.split()
        if len(parts) > 1:
            cmd, *args = parts
        else:
            cmd, args = mcp_script, []

        servers["legacy-alchemy"] = {
            "command": cmd,
            "args": args,
            "env": {},
            "disabled": False,
        }
        mcp_json_path.write_text(json.dumps(existing, indent=2) + "\n")
        console.print(f"  [green]✔[/]  Wrote [bold]{mcp_json_path.relative_to(ws)}[/]")

    # ------------------------------------------------------------------
    # 2.  .kiro/steering/legacy-alchemy.md
    # ------------------------------------------------------------------
    steering_dir.mkdir(parents=True, exist_ok=True)

    if steering_path.exists() and not force:
        console.print(f"  [yellow]⚠[/]  Steering file already exists — skipping (use --force to overwrite)")
    else:
        steering_path.write_text(STEERING_CONTENT)
        console.print(f"  [green]✔[/]  Wrote [bold]{steering_path.relative_to(ws)}[/]")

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
                "[bold]Restart the MCP server[/] in Kiro (search [italic]MCP[/] in the command palette)\n"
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
