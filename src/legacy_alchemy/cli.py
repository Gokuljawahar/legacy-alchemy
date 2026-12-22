"""Entry point for the legacy-alchemy CLI."""

from __future__ import annotations

import sys
import tomllib
from pathlib import Path
from typing import Any

import click
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich.tree import Tree

from legacy_alchemy import __version__
from legacy_alchemy.init import CONFIG_FILE, LEGACY_DIR, is_initialized, run_init
from legacy_alchemy.install import InstallError, run_install

console = Console()


def _require_init(cwd: Path) -> Path:
    """Return the .legacy-alchemy/ path or abort with a friendly message."""
    if not is_initialized(cwd):
        console.print(
            "[yellow]No legacy-alchemy project found.[/] "
            "Run [bold cyan]legacy-alchemy init[/] first."
        )
        raise click.Abort()
    return cwd / LEGACY_DIR


# ---------------------------------------------------------------------------
# Root group
# ---------------------------------------------------------------------------


def use_replacement_for_unencodable_output() -> None:
    """Print "?" instead of crashing when the console cannot encode a symbol.

    A redirected stdout on Windows uses the ANSI code page, which has no ✔ or
    ⚠. The encoding is kept, so whatever reads the pipe still decodes it.
    """
    for stream in (sys.stdout, sys.stderr):
        encoding = getattr(stream, "encoding", None)
        reconfigure = getattr(stream, "reconfigure", None)
        if not encoding or reconfigure is None:
            continue
        try:
            "✔⚠—→".encode(encoding)
        except UnicodeEncodeError:
            reconfigure(errors="replace")
        except LookupError:
            continue


@click.group()
@click.version_option(version=__version__, prog_name="legacy-alchemy")
def main() -> None:
    """Legacy Alchemy — transform legacy code into modernisation specs.

    \b
    Workflow:
      1. legacy-alchemy init            initialise project
      2. legacy-alchemy analyze <src>   run the multi-agent pipeline
      3. legacy-alchemy status          check progress
      4. legacy-alchemy spec list       browse generated specs
    """
    use_replacement_for_unencodable_output()


# ---------------------------------------------------------------------------
# init
# ---------------------------------------------------------------------------


@main.command()
@click.argument("directory", required=False, default=None)
@click.option(
    "--name", "-n", default=None, help="Project name (default: directory name)."
)
@click.option("--description", "-d", default="", help="Short project description.")
@click.option(
    "--force", "-f", is_flag=True, help="Reinitialise even if already set up."
)
def init(
    directory: str | None, name: str | None, description: str, force: bool
) -> None:
    """Initialise a legacy-alchemy project (like git init)."""
    run_init(directory, name, description, force)


# ---------------------------------------------------------------------------
# info
# ---------------------------------------------------------------------------


@main.command()
def info() -> None:
    """Show project configuration and pipeline overview."""
    cwd = Path.cwd()
    legacy_dir = _require_init(cwd)

    with open(legacy_dir / CONFIG_FILE, "rb") as f:
        config = tomllib.load(f)

    project = config.get("project", {})

    table = Table(show_header=False, box=None, padding=(0, 2))
    table.add_column(style="dim", width=14)
    table.add_column(style="bold")
    table.add_row("Name", project.get("name", "—"))
    table.add_row("Description", project.get("description") or "—")
    table.add_row("Created", project.get("created_at", "—"))
    table.add_row("Version", f"legacy-alchemy {__version__}")
    table.add_row("Config", str(legacy_dir / CONFIG_FILE))

    # Show pipeline state if DB exists
    from legacy_alchemy.store.progress import DB_FILE, MigrationState

    if (legacy_dir / DB_FILE).exists():
        state = MigrationState()
        state.load(legacy_dir)
        prog = state.progress()
        table.add_row(
            "Pipeline",
            f"{state.pipeline_status.value}  ({prog['total']} modules tracked)",
        )
        table.add_row("Source root", state.source_root or "—")

    console.print()
    console.print("  [bold green]legacy-alchemy[/] project")
    console.print()
    console.print(table)
    console.print()


# ---------------------------------------------------------------------------
# analyze
# ---------------------------------------------------------------------------


@main.command()
@click.argument(
    "source",
    required=False,
    default=None,
    metavar="SOURCE_DIR",
    type=click.Path(exists=True, file_okay=False, path_type=Path),
)
@click.option(
    "--force", "-f", is_flag=True, help="Re-run even if pipeline already completed."
)
def analyze(source: Path | None, force: bool) -> None:
    """Parse SOURCE_DIR and build the code graph (deterministic, no LLM).

    SOURCE_DIR defaults to the current directory.

    \b
    Stages:
      Scan / Parse   files, symbols, imports, calls
      Graph          stored in .legacy-alchemy/state.db
      Archaeologist  file boundaries and architectural tiers
      Reconcile      keeps specs whose source is unchanged

    Specs are then written by your coding agent's LLM (e.g. Kiro)
    through the la_spec_next / la_spec_context / la_spec_write MCP tools.
    """
    from legacy_alchemy.agents.orchestrator import run_pipeline

    cwd = Path.cwd()
    legacy_dir = _require_init(cwd)
    source_root = source or cwd

    console.print(
        Panel(
            Text.from_markup(
                f"[bold cyan]Source[/] : {source_root}\n"
                f"[bold cyan]State  [/] : {legacy_dir}\n"
            ),
            title="[bold]Legacy Alchemy — analyze[/]",
            border_style="cyan",
        )
    )

    run_pipeline(source_root, legacy_dir, force=force)


# ---------------------------------------------------------------------------
# status
# ---------------------------------------------------------------------------


@main.command()
def status() -> None:
    """Show migration progress for every tracked module."""
    from legacy_alchemy.store.progress import DB_FILE, MigrationState

    cwd = Path.cwd()
    legacy_dir = _require_init(cwd)

    if not (legacy_dir / DB_FILE).exists():
        console.print(
            "[yellow]No pipeline state found.[/] Run [bold cyan]legacy-alchemy "
            "analyze[/] first."
        )
        return

    state = MigrationState()
    state.load(legacy_dir)

    prog = state.progress()
    pipeline = state.pipeline_status.value
    modules = state.modules  # dict[str, ModuleState]

    status_colors = {
        "pending": "dim",
        "analyzing": "yellow",
        "analyzed": "blue",
        "spec_ready": "green",
        "error": "red",
    }

    # Progress table
    prog_table = Table(show_header=True, header_style="bold", title="Pipeline Status")
    prog_table.add_column("Status", style="dim")
    prog_table.add_column("Count", justify="right")
    prog_table.add_column("Bar")
    total = prog.get("total", 1) or 1
    for status_key, color in status_colors.items():
        n = prog.get(status_key, 0)
        bar = "█" * int(n / total * 20)
        prog_table.add_row(status_key, str(n), f"[{color}]{bar}[/]")
    prog_table.add_row("[bold]total[/]", str(prog.get("total", 0)), "")
    prog_table.add_row("[bold]pipeline[/]", f"[cyan]{pipeline}[/]", "")

    console.print()
    console.print(prog_table)

    # Module detail table
    detail = Table(
        show_header=True,
        header_style="bold cyan",
        title="Module Detail",
        show_lines=False,
    )
    detail.add_column("Module", no_wrap=False, max_width=50)
    detail.add_column("Lang", width=10)
    detail.add_column("Status", width=12)
    detail.add_column("Rules", justify="right", width=6)
    detail.add_column("Spec", width=6)

    for rel, mod in sorted(modules.items()):
        s = mod.status.value
        color = status_colors.get(s, "white")
        rules = len(mod.business_rules)
        has_spec = "✔" if mod.spec_path else "—"
        detail.add_row(
            rel,
            mod.language or "—",
            f"[{color}]{s}[/]",
            str(rules),
            f"[green]{has_spec}[/]" if has_spec == "✔" else has_spec,
        )

    console.print()
    console.print(detail)
    console.print()


# ---------------------------------------------------------------------------
# spec
# ---------------------------------------------------------------------------


@main.group()
def spec() -> None:
    """Browse and inspect generated Language-Agnostic Specs."""


@spec.command(name="list")
def spec_list() -> None:
    """List all generated specs."""
    cwd = Path.cwd()
    legacy_dir = _require_init(cwd)
    specs_dir = legacy_dir / "specs"

    if not specs_dir.exists() or not any(specs_dir.iterdir()):
        console.print(
            "[yellow]No specs generated yet.[/] Run [bold cyan]legacy-alchemy "
            "analyze[/] first."
        )
        return

    tree = Tree(f"[bold cyan]{specs_dir}[/]")
    for spec_file in sorted(specs_dir.glob("*.md")):
        size = spec_file.stat().st_size
        tree.add(f"[green]{spec_file.name}[/]  [dim]{size:,} bytes[/]")

    console.print()
    console.print(tree)
    console.print()


@spec.command(name="show")
@click.argument("spec_name")
def spec_show(spec_name: str) -> None:
    """Print the content of a spec file.

    SPEC_NAME is the filename (with or without .md) from `spec list`.
    """
    from rich.markdown import Markdown

    cwd = Path.cwd()
    legacy_dir = _require_init(cwd)
    specs_dir = legacy_dir / "specs"

    name = spec_name if spec_name.endswith(".md") else spec_name + ".md"
    path = specs_dir / name

    if not path.exists():
        console.print(f"[red]Spec not found:[/] {name}")
        sys.exit(1)

    md = Markdown(path.read_text(encoding="utf-8"))
    console.print(md)


@spec.command(name="export")
@click.argument("output_dir", type=click.Path(path_type=Path))
def spec_export(output_dir: Path) -> None:
    """Copy all specs to OUTPUT_DIR."""
    import shutil

    cwd = Path.cwd()
    legacy_dir = _require_init(cwd)
    specs_dir = legacy_dir / "specs"

    if not specs_dir.exists():
        console.print("[yellow]No specs to export.[/]")
        return

    output_dir.mkdir(parents=True, exist_ok=True)
    count = 0
    for spec_file in specs_dir.glob("*.md"):
        shutil.copy2(spec_file, output_dir / spec_file.name)
        count += 1

    console.print(
        f"[green]✔[/] Exported [bold]{count}[/] spec(s) to [cyan]{output_dir}[/]"
    )


# ---------------------------------------------------------------------------
# grammars  — build the tree-sitter grammars for legacy languages
# ---------------------------------------------------------------------------


@main.group(name="grammars")
def grammars_group() -> None:
    """List and build the tree-sitter grammars used to parse legacy languages."""


@grammars_group.command(name="list")
def grammars_list() -> None:
    """Show every catalog language, its grammar and whether it is built."""
    from legacy_alchemy import grammars

    cat = grammars.catalog()
    table = Table(show_header=True, header_style="bold cyan", title="Languages")
    table.add_column("Language")
    table.add_column("Extensions", max_width=34)
    table.add_column("Grammar")
    table.add_column("Query")
    table.add_column("Built")
    table.add_column("Status")
    for lang in cat.languages.values():
        built = "—"
        if lang.grammar:
            built = (
                "[green]yes[/]"
                if grammars.is_built(cat.grammars[lang.grammar])
                else "[yellow]no[/]"
            )
        query = "—"
        if lang.query:
            query = (
                "[green]yes[/]"
                if (grammars.QUERIES_DIR / lang.query).exists()
                else "[red]missing[/]"
            )
        table.add_row(
            lang.label,
            " ".join(lang.extensions),
            lang.grammar or "—",
            query,
            built,
            lang.status,
        )
    for u in cat.unsupported.values():
        table.add_row(
            f"[dim]{u.label}[/]",
            " ".join(u.extensions),
            "—",
            "—",
            "—",
            "[dim]not parsed[/]",
        )
    console.print()
    console.print(table)
    console.print(f"\n  [dim]Cache:[/] {grammars.home() / 'grammars'}\n")


@grammars_group.command(name="build")
@click.argument("names", nargs=-1)
@click.option(
    "--all", "build_all", is_flag=True, help="Build every grammar in the catalog."
)
@click.option("--force", "-f", is_flag=True, help="Rebuild even if already built.")
def grammars_build(names: tuple[str, ...], build_all: bool, force: bool) -> None:
    """Fetch and compile grammars. NAMES are grammar or language ids
    (e.g. powerscript, powerbuilder, cobol)."""
    from legacy_alchemy import grammars

    cat = grammars.catalog()
    if build_all:
        ids = list(cat.grammars)
    else:
        ids = []
        for n in names:
            gid = (
                n
                if n in cat.grammars
                else (cat.languages[n].grammar if n in cat.languages else None)
            )
            if not gid:
                console.print(f"[red]Unknown grammar or language:[/] {n}")
                sys.exit(1)
            if gid not in ids:
                ids.append(gid)
    if not ids:
        console.print(
            "Name one or more grammars, or use [bold cyan]--all[/]. "
            "See [bold cyan]legacy-alchemy grammars list[/]."
        )
        sys.exit(1)

    results = grammars.build_many(
        ids, force=force, log=lambda m: console.print(f"  [dim]{m}[/]")
    )
    failed = {g: r for g, r in results.items() if r != "ok"}
    for gid in ids:
        if gid in failed:
            console.print(f"  [red]✗[/] {gid}: {failed[gid].splitlines()[0]}")
        else:
            console.print(f"  [green]✔[/] {gid}")
    if failed:
        sys.exit(1)


# ---------------------------------------------------------------------------
# search  — FTS5 full-text search over module summaries
# ---------------------------------------------------------------------------


@main.command()
@click.argument("query")
@click.option(
    "--limit", "-n", default=20, show_default=True, help="Maximum number of results."
)
def search(query: str, limit: int) -> None:
    """Full-text search over module summaries.

    QUERY uses FTS5 syntax: words, AND, OR, NOT, phrase "exact match".

    \b
    Examples:
      legacy-alchemy search payment
      legacy-alchemy search "auth OR login"
      legacy-alchemy search "NOT test"
    """
    from rich.table import Table as RichTable

    from legacy_alchemy.store.progress import DB_FILE, MigrationState

    cwd = Path.cwd()
    legacy_dir = _require_init(cwd)

    if not (legacy_dir / DB_FILE).exists():
        console.print(
            "[yellow]No pipeline state found.[/] Run [bold cyan]legacy-alchemy "
            "analyze[/] first."
        )
        return

    state = MigrationState()
    state.load(legacy_dir)
    results = state.search_summaries(query, limit=limit)

    if not results:
        console.print(f"[yellow]No modules matched[/] [bold]{query!r}[/]")
        return

    table = RichTable(title=f"Search: {query!r}", header_style="bold cyan")
    table.add_column("Module", no_wrap=False, max_width=55)
    table.add_column("Snippet")

    for r in results:
        table.add_row(
            f"[green]{r['relative_path']}[/]",
            r.get("snippet", ""),
        )

    console.print()
    console.print(table)
    console.print(f"\n  [dim]{len(results)} result(s)[/]\n")


# ---------------------------------------------------------------------------
# install  — wire Legacy Alchemy into Kiro as an MCP server
# ---------------------------------------------------------------------------


@main.command()
@click.argument(
    "workspace",
    required=False,
    default=None,
    metavar="WORKSPACE_DIR",
    type=click.Path(file_okay=False, path_type=Path),
)
@click.option(
    "--force",
    "-f",
    is_flag=True,
    help="Overwrite existing MCP entry and steering file.",
)
@click.option(
    "--absolute-path",
    is_flag=True,
    help="Point the MCP entry at this environment's absolute server path "
    "instead of the legacy-alchemy-mcp command on PATH.",
)
def install(workspace: Path | None, force: bool, absolute_path: bool) -> None:
    """Install Legacy Alchemy as a Kiro MCP server in WORKSPACE_DIR.

    \b
    What this does:
      1. Writes .kiro/settings/mcp.json  — registers legacy-alchemy-mcp
      2. Writes .kiro/steering/legacy-alchemy.md  — teaches Kiro agents
         which tools exist and how to use them

    WORKSPACE_DIR defaults to the nearest .kiro or .git root (cwd if none found).

    \b
    After installing, open Kiro's command palette → "MCP: Restart Servers"
    then ask the agent:  "Analyse src/ with legacy-alchemy"
    """
    try:
        run_install(
            str(workspace) if workspace else None,
            force=force,
            absolute_path=absolute_path,
        )
    except InstallError as exc:
        raise click.ClickException(str(exc)) from exc


# ---------------------------------------------------------------------------
# ask  — multi-agent Q&A on the analysed codebase
# ---------------------------------------------------------------------------


@main.command()
@click.argument("question")
@click.option(
    "--role",
    "-r",
    default=None,
    help="Use one lens (e.g. qa_engineer, sre, security_engineer).",
)
@click.option(
    "--max-roles",
    "-n",
    default=5,
    show_default=True,
    help="Maximum number of lenses in one answer.",
)
@click.option("--list-roles", "-l", is_flag=True, help="List all lenses and exit.")
@click.option(
    "--no-save", is_flag=True, help="Print the answer but do not write a spec file."
)
def ask(
    question: str, role: str | None, max_roles: int, list_roles: bool, no_save: bool
) -> None:
    """Answer a question with graph facts and the matching lens checklists.

    Each lens (security, QA, SRE and so on) lists the files and graph facts
    that bear on it, then its checks and recommendations. No model is called.

    \b
    Examples:
      legacy-alchemy ask "How do I modernise the payment module?"
      legacy-alchemy ask "What is the test coverage story for auth?"
      legacy-alchemy ask "How is this service deployed?" --role devops_engineer
      legacy-alchemy ask "List roles" --list-roles
    """
    from rich.markdown import Markdown as RichMarkdown

    from legacy_alchemy.agents import lenses
    from legacy_alchemy.services.query import NoIndex, load_query
    from legacy_alchemy.store.progress import DB_FILE, MigrationState

    if list_roles:
        table = Table(title="Available Lenses", header_style="bold cyan")
        table.add_column("ID", style="cyan", no_wrap=True)
        table.add_column("Label", style="bold")
        table.add_column("Description", style="dim")
        table.add_column("Keywords", style="dim", max_width=50)
        for item in lenses.load_lenses().values():
            table.add_row(
                item.id,
                item.label,
                item.description,
                ", ".join(item.keywords[:6]) + "…",
            )
        console.print(table)
        return

    cwd = Path.cwd()
    legacy_dir = _require_init(cwd)

    if not (legacy_dir / DB_FILE).exists():
        console.print(
            "[yellow]No pipeline state found.[/] Run [bold cyan]legacy-alchemy "
            "analyze[/] first."
        )
        return

    try:
        graph = load_query(legacy_dir)
    except NoIndex:
        console.print(
            "[yellow]No graph found.[/] Run [bold cyan]legacy-alchemy analyze[/] first."
        )
        return

    state = MigrationState()
    state.load(legacy_dir)

    if role:
        lens = lenses.load_lenses().get(role)
        if lens is None:
            console.print(
                f"[red]Unknown role:[/] {role!r}. Use --list-roles to see available "
                f"roles."
            )
            graph.close()
            state.close()
            raise click.exceptions.Exit(1)
        console.print(f"\n  [cyan]Agent:[/] {lens.label}")
        console.print(f"  [dim]Question:[/] {question}\n")
        answer = lenses.run_lens(role, question, graph, state)
        if answer:
            partial = state.partial_files()
            md = "\n".join(
                lenses.partial_banner(partial)
                + [lenses.render_section(answer, graph, partial)]
            )
            console.print(RichMarkdown(md))
    else:
        console.print(
            f"\n  [bold cyan]Routing[/]  {lenses.describe_routing(question)}\n"
        )
        answer_md = lenses.ask(
            question,
            graph,
            state,
            max_lenses=max_roles,
            legacy_dir=None if no_save else legacy_dir,
        )
        console.print(RichMarkdown(answer_md))
        if not no_save:
            import re as _re

            topic = lenses.extract_topic(question)
            safe = _re.sub(r"[^a-z0-9]+", "-", topic.lower()).strip("-")
            console.print(f"\n  [dim]Spec saved:[/] .legacy-alchemy/specs/{safe}.md\n")

    graph.close()
    state.close()


# ---------------------------------------------------------------------------
# run / approve: the spec workflow (platform-v1 task 17)
# ---------------------------------------------------------------------------


def _workflow_options(
    legacy_dir: Path,
    workers: int = 2,
    timeout: int = 600,
    max_budget_usd: float | None = None,
    model: str | None = None,
    max_calls: int | None = None,
) -> Any:
    from legacy_alchemy.workflow.runners import ClaudeCodeRunner
    from legacy_alchemy.workflow.specs import Options

    return Options(
        legacy_dir=legacy_dir,
        runner=ClaudeCodeRunner(model=model),
        workers=workers,
        timeout_s=float(timeout),
        max_budget_usd=max_budget_usd,
        max_calls=max_calls,
    )


def _print_run(report: Any) -> None:
    table = Table(header_style="bold cyan")
    table.add_column("Module")
    table.add_column("Status")
    table.add_column("Why", style="dim")
    for module, p in sorted(report.modules.items()):
        table.add_row(module, p["status"], p.get("reason", ""))
    console.print(table)
    if report.limit_reached:
        limit = report.max_calls
        console.print(
            f"\n  Stopped at this run's limit of {limit} agent calls "
            f"({report.calls} made). A plain [bold cyan]legacy-alchemy run[/] "
            "keeps this limit; to continue, raise it with "
            f"[bold cyan]legacy-alchemy run --max-calls N[/] with N higher than "
            f"{limit}.\n"
        )
    if report.awaiting_approval is not None:
        console.print(
            "\n  Specs wait for approval: [bold cyan]legacy-alchemy approve "
            '--author NAME --reason "..."[/] (or [bold]--reject[/])\n'
        )


@main.command(name="run")
@click.option(
    "--workers",
    "-w",
    default=2,
    show_default=True,
    type=click.IntRange(1, 16),
    help="Agents running at once.",
)
@click.option(
    "--timeout",
    default=600,
    show_default=True,
    type=click.IntRange(30, 7200),
    help="Seconds one agent call may take before it is stopped.",
)
@click.option(
    "--max-budget-usd",
    type=click.FloatRange(min=0.01),
    default=None,
    help="Spending limit for one agent call (passed to Claude Code).",
)
@click.option("--model", default=None, help="Claude Code model (default: its own).")
@click.option(
    "--max-calls",
    type=click.IntRange(min=1),
    default=None,
    help=(
        "Most agent calls for the whole run, counted across resumes and saved "
        "with the run. A plain `run` keeps it; give a higher one to continue."
    ),
)
@click.option("--yes", is_flag=True, help="Start without asking first.")
def run_cmd(
    workers: int,
    timeout: int,
    max_budget_usd: float | None,
    model: str | None,
    max_calls: int | None,
    yes: bool,
) -> None:
    """Write and review a spec for every module with Claude Code.

    Each module gets an Analyst run and a Reviewer run, read-only, in your own
    Claude Code with your subscription. A stopped run resumes where it was.
    """
    from legacy_alchemy.services.query import STATE_DB
    from legacy_alchemy.workflow.lock import RunLocked
    from legacy_alchemy.workflow.specs import run_specs

    legacy_dir = _require_init(Path.cwd())
    if not (legacy_dir / STATE_DB).exists():
        console.print(
            "[yellow]Nothing indexed.[/] Run [bold cyan]legacy-alchemy analyze[/] "
            "first."
        )
        raise click.exceptions.Exit(1)
    if not yes:
        click.confirm(
            "This starts Claude Code agents, which use your subscription. Continue?",
            abort=True,
        )
    options = _workflow_options(
        legacy_dir, workers, timeout, max_budget_usd, model, max_calls
    )
    try:
        report = run_specs(options)
    except RunLocked as exc:
        console.print(f"[yellow]{exc}[/]")
        raise click.exceptions.Exit(1) from exc
    except KeyboardInterrupt as exc:
        console.print(
            "\n[yellow]Stopped.[/] The running agents were stopped. "
            "[bold cyan]legacy-alchemy run[/] continues and makes the stopped "
            "calls again."
        )
        raise click.exceptions.Exit(130) from exc
    _print_run(report)


@main.command()
@click.option("--author", required=True, help="Who decides.")
@click.option("--reason", required=True, help="Why, in a sentence.")
@click.option("--reject", is_flag=True, help="Do not approve the specs.")
def approve(author: str, reason: str, reject: bool) -> None:
    """Approve (or reject) the specs a run is waiting on. Not an MCP tool."""
    from legacy_alchemy.workflow.lock import RunLocked
    from legacy_alchemy.workflow.specs import NothingToApprove, approve_specs

    legacy_dir = _require_init(Path.cwd())
    try:
        report = approve_specs(
            _workflow_options(legacy_dir),
            approve=not reject,
            author=author,
            reason=reason,
        )
    except NothingToApprove as exc:
        console.print(
            "[yellow]Nothing waits for approval.[/] Start one with "
            "[bold cyan]legacy-alchemy run[/]."
        )
        raise click.exceptions.Exit(1) from exc
    except RunLocked as exc:
        console.print(f"[yellow]{exc}[/]")
        raise click.exceptions.Exit(1) from exc
    _print_run(report)
