"""Logic for the `init` command."""

from __future__ import annotations

import datetime
import os
from collections.abc import Callable
from pathlib import Path

import click
from rich.console import Console
from rich.padding import Padding
from rich.panel import Panel
from rich.text import Text

console = Console()

LEGACY_DIR = ".legacy-alchemy"
CONFIG_FILE = "config.toml"
IGNORE_FILE = ".legacyignore"


def _legacy_dir(cwd: Path) -> Path:
    return cwd / LEGACY_DIR


def is_initialized(cwd: Path) -> bool:
    return (_legacy_dir(cwd) / CONFIG_FILE).exists()


def _write_config(cwd: Path, name: str, description: str) -> None:
    config_path = _legacy_dir(cwd) / CONFIG_FILE
    now = datetime.datetime.now(datetime.UTC).isoformat()
    config_path.write_text(
        f"# legacy-alchemy project config\n"
        f"\n"
        f"[project]\n"
        f'name        = "{name}"\n'
        f'description = "{description}"\n'
        f'created_at  = "{now}"\n'
        f"\n"
        f"[alchemy]\n"
        f'version = "1"\n',
        encoding="utf-8",
        newline="\n",
    )


def _write_ignore(cwd: Path) -> None:
    ignore_path = cwd / IGNORE_FILE
    if not ignore_path.exists():
        ignore_path.write_text(
            "# Files and directories legacy-alchemy should ignore\n"
            ".venv/\n"
            "__pycache__/\n"
            "*.pyc\n"
            ".git/\n"
            "dist/\n"
            "build/\n",
            encoding="utf-8",
            newline="\n",
        )


def create_project(cwd: Path, name: str, description: str = "") -> None:
    """The files of a project, without a word on the screen."""
    _legacy_dir(cwd).mkdir(exist_ok=True)
    _write_config(cwd, name, description)
    _write_ignore(cwd)


def run_init(
    directory: str | None, name: str | None, description: str, force: bool
) -> None:
    cwd = Path(directory).resolve() if directory else Path.cwd()

    if not cwd.exists():
        console.print(f"[red]✗[/] Directory [bold]{cwd}[/] does not exist.")
        raise click.Abort()

    if is_initialized(cwd) and not force:
        console.print(
            Panel(
                Text.from_markup(
                    f"[yellow]Already initialized.[/]\n\n"
                    f"[dim]Config:[/] {_legacy_dir(cwd) / CONFIG_FILE}\n\n"
                    "Use [bold cyan]--force[/] to reinitialize."
                ),
                title="[yellow]legacy-alchemy[/]",
                border_style="yellow",
            )
        )
        raise click.Abort()

    project_name = name or cwd.name
    steps: list[tuple[str, Callable[[], object]]] = [
        (
            "Creating [bold].legacy-alchemy/[/] directory",
            lambda: _legacy_dir(cwd).mkdir(exist_ok=True),
        ),
        (
            "Writing [bold]config.toml[/]",
            lambda: _write_config(cwd, project_name, description),
        ),
        ("Writing [bold].legacyignore[/]", lambda: _write_ignore(cwd)),
    ]

    console.print()
    for label, action in steps:
        action()
        console.print(f"  [green]✔[/]  {label}")

    try:
        rel = os.path.relpath(cwd)
    except ValueError:
        # Windows: the target is on another drive than the current directory,
        # so there is no relative path. Show the absolute one.
        rel = str(cwd)
    console.print(
        Padding(
            Panel(
                Text.from_markup(
                    f"[bold green]Initialized[/] legacy-alchemy project [bold "
                    f"cyan]{project_name}[/]\n\n"
                    f"[dim]Location :[/] {rel}/\n"
                    f"[dim]Config   :[/] {rel}/{LEGACY_DIR}/{CONFIG_FILE}\n"
                    f"[dim]Ignore   :[/] {rel}/{IGNORE_FILE}\n\n"
                    "Run [bold cyan]legacy-alchemy info[/] to inspect your project."
                ),
                title="[green]✔ Ready[/]",
                border_style="green",
            ),
            (1, 0, 0, 0),
        )
    )
