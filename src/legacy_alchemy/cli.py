"""Entry point for the legacy-alchemy CLI."""

from __future__ import annotations

import sys
import tomllib
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import click
from rich.console import Console
from rich.table import Table

from legacy_alchemy import __version__
from legacy_alchemy.init import CONFIG_FILE, LEGACY_DIR, is_initialized, run_init
from legacy_alchemy.install import InstallError, run_install, run_uninstall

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
      2. legacy-alchemy index <src>     parse the code into the graph
      3. legacy-alchemy run             agents write and review the specs
      4. legacy-alchemy approve         accept them, or reject with a reason
      5. legacy-alchemy status          the state of every module's spec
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
    """Show project configuration and what the index holds."""
    from legacy_alchemy.services.query import NoIndex, open_query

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
    try:
        with open_query(legacy_dir) as graph:
            stats = graph.stats()
            table.add_row("Index", f"{stats['files']} files, {stats['symbols']} units")
            table.add_row("Source root", str(graph.source_root))
    except NoIndex:
        pass

    console.print()
    console.print("  [bold green]legacy-alchemy[/] project")
    console.print()
    console.print(table)
    console.print()


# ---------------------------------------------------------------------------
# index (analyze is its old name)
# ---------------------------------------------------------------------------


@main.command(name="index")
@click.argument(
    "source",
    required=False,
    default=None,
    metavar="SOURCE_DIR",
    type=click.Path(exists=True, file_okay=False, path_type=Path),
)
@click.option("--force", "-f", is_flag=True, help="Parse every file again.")
def index_cmd(source: Path | None, force: bool) -> None:
    """Parse SOURCE_DIR into the code graph (deterministic, no model).

    SOURCE_DIR defaults to the current directory. Unchanged files are not
    parsed again. Then `legacy-alchemy run` writes the specs.
    """
    from legacy_alchemy.services.indexing import index_project
    from legacy_alchemy.services.query import STATE_DB, open_query
    from legacy_alchemy.store import open_store

    legacy_dir = _require_init(Path.cwd())
    root = (source or Path.cwd()).resolve()
    with open_store(legacy_dir / STATE_DB) as store:
        report = index_project(store, root, project_root=legacy_dir.parent, force=force)
    with open_query(legacy_dir) as graph:
        stats = graph.stats()
        partial = graph.partial_files()
    console.print()
    console.print(f"  Indexed {root}")
    from legacy_alchemy.languages import find_languages

    _print_language_errors(find_languages().errors)
    if not stats["files"]:
        console.print("  [yellow]No supported source files found.[/]")
        _print_not_legacy(report.not_legacy)
        console.print()
        return
    languages = ", ".join(f"{k} {v}" for k, v in stats["languages"].items())
    unconnected = stats["calls_seen"] - stats["calls_resolved"]
    console.print(f"  {stats['files']:>6} files: {languages}")
    console.print(
        f"  {'':>6} {len(report.parsed)} parsed, {len(report.reused)} unchanged, "
        f"{len(report.removed)} removed"
    )
    _print_not_legacy(report.not_legacy)
    console.print(f"  {stats['symbols']:>6} units")
    console.print(
        f"  {stats['calls_resolved']:>6} calls connected, {unconnected} not connected"
    )
    if partial:
        console.print(
            f"\n  [yellow]{len(partial)} file(s) not fully parsed.[/] Their units "
            "are unknown, not absent:"
        )
        for path, why in partial.items():
            console.print(f"    {path}  [dim]{why}[/]")
    console.print(
        "\n  Next: [bold cyan]legacy-alchemy run[/] writes and reviews a spec "
        "for every module.\n"
    )


def _print_not_legacy(files: dict[str, str]) -> None:
    """One line per language whose files were not indexed (Python)."""
    counts: dict[str, int] = {}
    for language in files.values():
        counts[language] = counts.get(language, 0) + 1
    for language, count in sorted(counts.items()):
        console.print(
            f"  {'':>6} [yellow]{count} {language} file(s) not indexed: "
            "not a legacy language[/]"
        )


main.add_command(
    click.Command(
        "analyze",
        callback=index_cmd.callback,
        params=index_cmd.params,
        help="Another name for `index`.",
        short_help="Another name for `index`.",
    )
)


# ---------------------------------------------------------------------------
# status
# ---------------------------------------------------------------------------

#: how each state looks: sign, word and colour together (docs/design)
_STATE_STYLE = {
    "accepted": ("✓", "green"),
    "waiting for approval": ("◆", "yellow"),
    "in progress": ("●", "blue"),
    "needs a human": ("◆", "yellow"),
    "waiting": ("○", "dim"),
    "rejected": ("✗", "red"),
    "stale": ("✗", "red"),
    "missing": ("○", "dim"),
}


def _state(state: str) -> str:
    sign, colour = _STATE_STYLE[state]
    return f"[{colour}]{sign} {state}[/]"


@contextmanager
def _specs() -> Iterator[Any]:
    """The project's specs, or None (with a message) before `analyze`."""
    from legacy_alchemy.services.query import NoIndex, load_query
    from legacy_alchemy.services.specs import SpecViews

    legacy_dir = _require_init(Path.cwd())
    try:
        graph = load_query(legacy_dir)
    except NoIndex:
        console.print(
            "[yellow]No pipeline state found.[/] Run [bold cyan]legacy-alchemy "
            "analyze[/] first."
        )
        yield None
        return
    try:
        yield SpecViews(graph, legacy_dir)
    finally:
        graph.close()


@main.command()
def status() -> None:
    """Show the state of every module's spec."""
    from legacy_alchemy.services.specs import ORDER

    with _specs() as views:  # says what to do when nothing is indexed
        if views is None:
            return
    session, said = _session(Path.cwd() / LEGACY_DIR)
    _submit(session, said, "/status")
    rows = said[-1].rows
    states = Counter(state for _, _, state, _, _ in rows)
    console.print()
    console.print(f"  {said[-1].title}")
    for state in ORDER:
        if states[state]:
            console.print(f"  {states[state]:>5}  {_state(state)}")
    detail = Table(header_style="bold cyan", title="Modules")
    detail.add_column("Module", no_wrap=False, max_width=50)
    detail.add_column("Lang", width=10)
    detail.add_column("Spec")
    detail.add_column("Rules", justify="right", width=6)
    detail.add_column("Why", style="dim")
    for module, language, state, rules, why in rows:
        detail.add_row(module, language, _state(state), rules, why)
    console.print()
    console.print(detail)
    console.print()


# ---------------------------------------------------------------------------
# spec
# ---------------------------------------------------------------------------


@main.group()
def spec() -> None:
    """Browse and export the specs the agents wrote."""


@spec.command(name="list")
def spec_list() -> None:
    """List the current spec of every module that has one."""
    with _specs() as views:
        written = [s for s in views.overview() if s.spec_id] if views else []
    if not written:
        console.print(
            "[yellow]No specs generated yet.[/] Run [bold cyan]legacy-alchemy "
            "run[/] first."
        )
        return
    table = Table(header_style="bold cyan", title="Specs")
    table.add_column("Module")
    table.add_column("Spec")
    table.add_column("Rules", justify="right")
    table.add_column("File", style="dim")
    for s in written:
        table.add_row(s.module_path, _state(s.state), str(s.rules), s.location or "—")
    console.print()
    console.print(table)
    console.print()


@spec.command(name="show")
@click.argument("spec_name")
def spec_show(spec_name: str) -> None:
    """Print the current spec of a module.

    SPEC_NAME is the module path from `spec list`, or its file name.
    """
    from rich.markdown import Markdown

    from legacy_alchemy.services.specs import MARKER

    with _specs() as views:
        module = views.find(spec_name) if views else None
        spec = views.current(module) if module else None
        text = views.render(spec) if spec else ""
    if not text:
        console.print(f"[red]Spec not found:[/] {spec_name}")
        sys.exit(1)
    console.print(Markdown(text.removeprefix(MARKER + "\n")))


@spec.command(name="export")
@click.argument("output_dir", type=click.Path(path_type=Path))
def spec_export(output_dir: Path) -> None:
    """Write the current spec of every module to OUTPUT_DIR as Markdown."""
    with _specs() as views:
        written = [s for s in views.overview() if s.spec_id] if views else []
        for s in written:
            views.write(s.module_path, output_dir)
    if not written:
        console.print("[yellow]No specs to export.[/]")
        return
    console.print(
        f"[green]✔[/] Exported [bold]{len(written)}[/] spec(s) to [cyan]{output_dir}[/]"
    )


# ---------------------------------------------------------------------------
# grammars  — build the tree-sitter grammars for legacy languages
# ---------------------------------------------------------------------------


@main.group(name="grammars")
def grammars_group() -> None:
    """List and build the tree-sitter grammars used to parse legacy languages."""


@grammars_group.command(name="list")
def grammars_list() -> None:
    """Show every language, its grammar and whether it is built."""
    from legacy_alchemy import grammars
    from legacy_alchemy.languages import find_languages

    found = find_languages()
    table = Table(show_header=True, header_style="bold cyan", title="Languages")
    table.add_column("Language")
    table.add_column("Extensions", max_width=34)
    table.add_column("Grammar")
    table.add_column("Query")
    table.add_column("Built")
    table.add_column("Status")
    for lang in found.languages.values():
        built = "—"
        if lang.grammar:
            built = (
                "[green]yes[/]" if grammars.is_built(lang.grammar) else "[yellow]no[/]"
            )
        table.add_row(
            lang.label,
            " ".join(lang.extensions),
            lang.grammar.id if lang.grammar else "—",
            "[green]yes[/]" if lang.query else "—",
            built,
            lang.status,
        )
    console.print()
    console.print(table)
    _print_language_errors(found.errors)
    console.print(f"\n  [dim]Cache:[/] {grammars.home() / 'grammars'}\n")


def _print_language_errors(errors: dict[str, str]) -> None:
    for where, why in errors.items():
        console.print(f"  [yellow]Language skipped:[/] {where}: {why}")


@grammars_group.command(name="build")
@click.argument("names", nargs=-1)
@click.option(
    "--all", "build_all", is_flag=True, help="Build every language's grammar."
)
@click.option("--force", "-f", is_flag=True, help="Rebuild even if already built.")
def grammars_build(names: tuple[str, ...], build_all: bool, force: bool) -> None:
    """Fetch and compile grammars. NAMES are language or grammar ids
    (e.g. cobol, powerbuilder, powerscript)."""
    from legacy_alchemy import grammars
    from legacy_alchemy.languages import find_languages

    specs = {
        lang.grammar.id: lang.grammar
        for lang in find_languages().languages.values()
        if lang.grammar
    }
    by_language = {
        lang.id: lang.grammar.id
        for lang in find_languages().languages.values()
        if lang.grammar
    }
    if build_all:
        ids = list(specs)
    else:
        ids = []
        for n in names:
            gid = n if n in specs else by_language.get(n)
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
        [specs[g] for g in ids],
        force=force,
        log=lambda m: console.print(f"  [dim]{m}[/]"),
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
# search  — unit names, spec purposes and rule statements
# ---------------------------------------------------------------------------


@main.command()
@click.argument("query")
@click.option(
    "--limit", "-n", default=20, show_default=True, help="Maximum number of results."
)
def search(query: str, limit: int) -> None:
    """Find units by name, and specs by purpose or rule statement.

    QUERY is plain text; case does not matter.

    \b
    Examples:
      legacy-alchemy search payment
      legacy-alchemy search CALC-INTEREST
    """
    with _specs() as views:
        if views is None:
            return
        results = views.search(query, limit)

    if not results:
        console.print(f"[yellow]Nothing matched[/] [bold]{query!r}[/]")
        return

    table = Table(title=f"Search: {query!r}", header_style="bold cyan")
    table.add_column("Kind", style="dim")
    table.add_column("Where", no_wrap=False, max_width=55)
    table.add_column("Match")
    for r in results:
        table.add_row(r["kind"], f"[green]{r['where']}[/]", r["match"])

    console.print()
    console.print(table)
    console.print(f"\n  [dim]{len(results)} result(s)[/]\n")


# ---------------------------------------------------------------------------
# install / uninstall: connect coding agents to a project
# ---------------------------------------------------------------------------


def _install_options(command: Callable[..., None]) -> Callable[..., None]:
    for decorate in (
        click.option("--yes", "-y", is_flag=True, help="Do not ask first."),
        click.option("--dry-run", is_flag=True, help="Show the changes and stop."),
        click.option(
            "--agent",
            "-a",
            "names",
            multiple=True,
            metavar="NAME",
            help="claude-code, codex, antigravity, kiro, cursor or copilot. "
            "Can be repeated.",
        ),
        click.argument(
            "workspace",
            required=False,
            default=None,
            metavar="[PROJECT_DIR]",
            type=click.Path(file_okay=False, path_type=Path),
        ),
    ):
        command = decorate(command)
    return command


@main.command()
@_install_options
@click.option("--force", "-f", is_flag=True, help="Replace our entry and instructions.")
@click.option(
    "--absolute-path",
    is_flag=True,
    help="Use this environment's server path instead of the legacy-alchemy-mcp "
    "command on PATH.",
)
def install(
    workspace: Path | None,
    names: tuple[str, ...],
    dry_run: bool,
    yes: bool,
    force: bool,
    absolute_path: bool,
) -> None:
    """Connect your coding agents to Legacy Alchemy in this project.

    Adds the MCP server to each agent's project configuration, with
    instructions for using it. Without --agent it looks for installed agents,
    shows the changes and asks. A file that is changed is backed up first.

    PROJECT_DIR defaults to the nearest folder with .git or .kiro.
    """
    try:
        run_install(
            workspace,
            names,
            force=force,
            absolute_path=absolute_path,
            dry_run=dry_run,
            yes=yes,
        )
    except InstallError as exc:
        raise click.ClickException(str(exc)) from exc


@main.command()
@_install_options
@click.option(
    "--force", "-f", is_flag=True, help="Also remove instructions you changed."
)
def uninstall(
    workspace: Path | None,
    names: tuple[str, ...],
    dry_run: bool,
    yes: bool,
    force: bool,
) -> None:
    """Disconnect coding agents from Legacy Alchemy in this project.

    Removes what `install` added and nothing else. The index and the specs in
    .legacy-alchemy/ stay.
    """
    try:
        run_uninstall(workspace, names, force=force, dry_run=dry_run, yes=yes)
    except InstallError as exc:
        raise click.ClickException(str(exc)) from exc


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
    from legacy_alchemy.workflow.stages.specs import Options

    return Options(
        legacy_dir=legacy_dir,
        runner=ClaudeCodeRunner(model=model),
        workers=workers,
        timeout_s=float(timeout),
        max_budget_usd=max_budget_usd,
        max_calls=max_calls,
    )


def _print_event(event: Any) -> None:
    """One line per event; called from several threads (Rich locks)."""
    from legacy_alchemy.workflow import events as ev

    line = ""
    if isinstance(event, ev.RunStarted):
        line = f"{event.modules} modules, {event.done} already done"
    elif isinstance(event, ev.WaveStarted):
        noun = "module" if event.modules == 1 else "modules"
        line = f"Wave {event.number} of {event.of}: {event.modules} {noun}"
    elif isinstance(event, ev.AgentStarted):
        line = f"  ● {event.module}  {event.role.capitalize()}"
    elif isinstance(event, ev.OutputRejected):
        why = event.errors[0].splitlines()[0] if event.errors else "no reason given"
        line = f"  ✗ {event.module}  {event.role.capitalize()} output rejected: {why}"
    elif isinstance(event, ev.ReviewDone) and event.verdict == "reject":
        line = f"  ✗ {event.module}  rejected: {'; '.join(event.findings)}"
    elif isinstance(event, ev.ModuleDone):
        sign, word = {
            "accepted": ("✓", "accepted"),
            "needs_human": ("◆", "needs you"),
            "waiting": ("○", "waiting"),
        }[event.status]
        line = f"  {sign} {event.module}  {word}"
        line += f": {event.reason}" if event.reason else ""
    if line:
        # agents' words and file names are not markup
        console.print(f"  {line}", markup=False, highlight=False)


def _session(
    legacy_dir: Path, new_options: Callable[[], Any] | None = None, author: str = ""
) -> tuple[Any, list[Any]]:
    """A session that prints the workflow's events, and the list of what the
    session itself said. The commands here say it in their own words."""
    from legacy_alchemy.session import events
    from legacy_alchemy.session.engine import Session

    said: list[Any] = []

    def emit(event: Any) -> None:
        if isinstance(event, events.Text | events.Table | events.Problem):
            said.append(event)
        _print_event(event)

    options = new_options or (lambda: _workflow_options(legacy_dir))
    return Session(legacy_dir.parent, options, emit, author), said


def _submit(session: Any, said: list[Any], line: str) -> None:
    """Submit *line* and wait for its end; exit 1 when it failed."""
    from legacy_alchemy.session.events import Problem

    session.submit(line)
    session.wait()
    problems = [event.message for event in said if isinstance(event, Problem)]
    for message in problems:
        console.print(message, style="yellow", markup=False)
    if problems:
        raise click.exceptions.Exit(1)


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
    for error in (report.approval or {}).get("write_errors", []):
        console.print(
            f"  [red]✗[/] Approved, but its Markdown file was not written: {error}"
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

    legacy_dir = _require_init(Path.cwd())
    if not (legacy_dir / STATE_DB).exists():
        console.print(
            "[yellow]Nothing indexed.[/] Run [bold cyan]legacy-alchemy analyze[/] "
            "first."
        )
        raise click.exceptions.Exit(1)
    session, said = _session(
        legacy_dir,
        lambda: _workflow_options(
            legacy_dir, workers, timeout, max_budget_usd, model, max_calls
        ),
    )
    session.cost_agreed = yes
    try:
        _submit(session, said, "/specs")
        if session.question:
            click.confirm(session.question.question, abort=True)
            _submit(session, said, "yes")
    except KeyboardInterrupt as exc:
        session.close()
        console.print(
            "\n[yellow]Stopped.[/] The running agents were stopped. "
            "[bold cyan]legacy-alchemy run[/] continues and makes the stopped "
            "calls again."
        )
        raise click.exceptions.Exit(130) from exc
    if session.report:
        _print_run(session.report)
    else:
        console.print(f"  {said[-1].markdown}")


@main.command()
@click.option("--author", required=True, help="Who decides.")
@click.option("--reason", required=True, help="Why, in a sentence.")
@click.option("--reject", is_flag=True, help="Do not approve the specs.")
def approve(author: str, reason: str, reject: bool) -> None:
    """Approve (or reject) the specs a run is waiting on. Not an MCP tool."""
    legacy_dir = _require_init(Path.cwd())
    session, said = _session(legacy_dir, author=author)
    _submit(session, said, f"/{'reject' if reject else 'approve'} {reason}")
    _submit(session, said, "yes")
    if session.question:  # it asks again
        console.print("[yellow]The specs changed just now.[/] Look again.")
        raise click.exceptions.Exit(1)
    _print_run(session.report)
