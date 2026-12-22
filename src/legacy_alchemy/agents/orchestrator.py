"""Orchestrator — drives the full Legacy Alchemy pipeline.

Pipeline stages:
  1. Scan      — discover source files, build FileNode list
  2. Graph     — build dependency graph, persist to .legacy-alchemy/code.rl (relate)
  3. Register  — register files in migration state
  4. Archaeologist — structural analysis, produces summaries
  5. Reconcile     — keep specs whose source is unchanged
  6. Done      — mark pipeline complete

Every stage is deterministic Python; no LLM is called. Modules end in
ANALYZED, ready for the coding agent's LLM to write their specs through the
la_spec_next / la_spec_context / la_spec_write MCP tools (see spec_writer).

Each stage updates persistent state so the pipeline is fully resumable.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from rich.console import Console
from rich.progress import (
    BarColumn,
    Progress,
    SpinnerColumn,
    TaskID,
    TaskProgressColumn,
    TextColumn,
)
from rich.table import Table

from legacy_alchemy.agents import archaeologist, spec_writer
from legacy_alchemy.graph import CodeGraph
from legacy_alchemy.scanner import parse_problem, scan
from legacy_alchemy.services.indexing import index_project
from legacy_alchemy.services.query import open_query
from legacy_alchemy.state import DB_FILE, MigrationState, ModuleStatus, PipelineStatus
from legacy_alchemy.state import _sync_fts as _sync_fts_import
from legacy_alchemy.store import open_store

console = Console()


def _stage(
    label: str, fn: Callable[[], int | None], progress: Progress, task_id: TaskID
) -> None:
    result = fn()
    count = result if isinstance(result, int) else 0
    progress.update(task_id, advance=1, description=f"[green]✔[/]  {label} ({count})")


def run_pipeline(
    source_root: Path,
    legacy_dir: Path,
    *,
    force: bool = False,
) -> MigrationState:
    """Execute (or resume) the full analysis pipeline.

    Args:
        source_root:  Directory containing the legacy codebase.
        legacy_dir:   The .legacy-alchemy/ directory for this project.
        force:        Re-run all stages even if already completed.

    Returns:
        The final MigrationState.
    """
    state = MigrationState()
    state.load(legacy_dir)

    if state.pipeline_status == PipelineStatus.COMPLETED and not force:
        console.print(
            "[yellow]Pipeline already completed.[/] "
            "Use [bold cyan]--force[/] to re-run."
        )
        return state

    # When forcing a re-run, reset all module statuses to PENDING
    if force and state.pipeline_status != PipelineStatus.IDLE:
        db = state._ensure_db()
        db.execute(
            "UPDATE modules SET status = ?, updated_at = ? WHERE 1",
            [ModuleStatus.PENDING.value, datetime.now(UTC).isoformat()],
        )
        db.execute("DELETE FROM business_rules")
        db.execute("DELETE FROM agent_memory")
        db.conn.commit()
        _sync_fts_import(db)

    # Modules a crashed run left half-done are processed again.
    state.reset_interrupted()

    graph = CodeGraph()

    stages = [
        "Scanning source files",
        "Building dependency graph",
        "Registering modules",
        "Archaeologist  — mapping boundaries",
        "Reconciling existing specs",
    ]

    console.print()
    state.mark_pipeline_running(str(source_root.resolve()))

    with Progress(
        SpinnerColumn(),
        TextColumn("{task.description}"),
        BarColumn(bar_width=30),
        TaskProgressColumn(),
        console=console,
        transient=False,
    ) as progress:
        task = progress.add_task("[cyan]Running pipeline…[/]", total=len(stages))

        # --- Stage 1: Scan ---
        nodes = scan(source_root)
        parse_problems = Counter(n.parsed.error for n in nodes if n.parsed.error)
        progress.update(
            task,
            advance=1,
            description=f"[green]✔[/]  {stages[0]} ({len(nodes)} files)",
        )

        if not nodes:
            console.print("[yellow]No supported source files found.[/]")
            state.mark_pipeline_failed()
            state.save(legacy_dir)
            return state

        # --- Stage 2: Graph ---
        # The index in SQLite answers every read. MigrationState writes to the
        # same file, so commit its work before the store takes the write lock.
        state.save(legacy_dir)
        with open_store(legacy_dir / DB_FILE) as store:
            index_project(store, source_root, project_root=legacy_dir.parent)
        # relate stays as the export behind la_graph_cypher (task 11)
        graph.load(legacy_dir)
        graph.build(nodes)
        graph.close()
        progress.update(task, advance=1, description=f"[green]✔[/]  {stages[1]}")

        # --- Stage 3: Register ---
        language_map = {n.relative_path: n.language for n in nodes}
        state.remove_missing({n.relative_path for n in nodes})
        state.register_modules([n.relative_path for n in nodes], language_map)
        # Interim: remember which files did not parse fully so `ask` can say so.
        # T8 replaces this with parse_status stored with the file.
        state.set_partial_files(
            {n.relative_path: p for n in nodes if (p := parse_problem(n.parsed))}
        )
        state.save(legacy_dir)
        progress.update(
            task,
            advance=1,
            description=f"[green]✔[/]  {stages[2]} ({len(nodes)} modules)",
        )

        with open_query(legacy_dir) as reads:
            # --- Stage 4: Archaeologist ---
            n_arch = archaeologist.run(reads, state)
            state.save(legacy_dir)
            progress.update(
                task, advance=1, description=f"[green]✔[/]  {stages[3]} ({n_arch})"
            )

            # --- Stage 5: Reconcile specs written in earlier runs ---
            n_waiting = spec_writer.reconcile(reads, state, legacy_dir)
            state.save(legacy_dir)
        progress.update(
            task,
            advance=1,
            description=f"[green]✔[/]  {stages[4]} ({n_waiting} need a spec)",
        )

    state.mark_pipeline_complete()
    state.save(legacy_dir)
    state.close()  # release write lock

    # Re-open for the summary table (read-only after completion)
    state = MigrationState()
    state.load(legacy_dir)

    # --- Summary table ---
    prog = state.progress()
    table = Table(
        title="Migration Progress", show_header=True, header_style="bold cyan"
    )
    table.add_column("Status", style="dim")
    table.add_column("Count", justify="right")
    for key, val in prog.items():
        style = "green" if key == "spec_ready" else ("bold" if key == "total" else "")
        table.add_row(key, str(val), style=style)

    console.print()
    console.print(table)
    for problem, count in parse_problems.most_common():
        console.print(
            f"[yellow]⚠ {count} file(s) not parsed:[/] {problem.splitlines()[0]}"
        )

    waiting = prog.get("analyzed", 0)
    console.print(f"\n[bold green]✔ Analysis done.[/] {waiting} module(s) need a spec.")
    if waiting:
        console.print(
            "  Specs are written by your coding agent's LLM. In Kiro, ask:\n"
            '  [italic cyan]"Write the legacy-alchemy specs for this project"[/]\n'
        )

    return state
