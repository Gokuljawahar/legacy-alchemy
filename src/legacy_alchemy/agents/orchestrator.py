"""Orchestrator — drives the full Legacy Alchemy pipeline.

Pipeline stages:
  1. Scan      — discover source files, build FileNode list
  2. Graph     — build dependency graph, persist to graph.json
  3. Register  — register files in migration state
  4. Archaeologist — structural analysis, produces summaries
  5. LogicMiner    — business-rule inference, populates agentic memory
  6. SpecWriter    — generates Language-Agnostic Specs (Markdown)
  7. Done      — mark pipeline complete

Each stage updates persistent state so the pipeline is fully resumable.
"""

from __future__ import annotations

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

from legacy_alchemy.agents import archaeologist, logic_miner, spec_writer
from legacy_alchemy.graph import CodeGraph
from legacy_alchemy.scanner import scan
from legacy_alchemy.state import (
    PARSE_PARTIAL_PREFIX,
    MigrationState,
    ModuleStatus,
    PipelineStatus,
)
from legacy_alchemy.state import _sync_fts as _sync_fts_import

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

    graph = CodeGraph()

    stages = [
        "Scanning source files",
        "Building dependency graph",
        "Registering modules",
        "Archaeologist  — mapping boundaries",
        "Logic Miner    — inferring rules",
        "Spec Writer    — generating specs",
    ]

    console.print()
    state.mark_pipeline_running(str(source_root))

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
        graph.load(legacy_dir)  # open/create the .rl store
        graph.build(nodes)
        # save() is a no-op for relate (writes are immediate), kept for API compat
        progress.update(task, advance=1, description=f"[green]✔[/]  {stages[1]}")

        # --- Stage 3: Register ---
        language_map = {n.relative_path: n.language for n in nodes}
        state.register_modules([n.relative_path for n in nodes], language_map)
        # Interim: remember which files did not parse so `ask` can say so. T8
        # replaces this with parse_status stored with the file.
        for n in nodes:
            if n.parse_error:
                state.memory_set(
                    f"{PARSE_PARTIAL_PREFIX}{n.relative_path}",
                    n.parse_error,
                    agent="scanner",
                )
        state.save(legacy_dir)
        progress.update(
            task,
            advance=1,
            description=f"[green]✔[/]  {stages[2]} ({len(nodes)} modules)",
        )

        # --- Stage 4: Archaeologist ---
        n_arch = archaeologist.run(graph, state)
        state.save(legacy_dir)
        progress.update(
            task, advance=1, description=f"[green]✔[/]  {stages[3]} ({n_arch})"
        )

        # --- Stage 5: Logic Miner ---
        n_miner = logic_miner.run(graph, state)
        state.save(legacy_dir)
        progress.update(
            task, advance=1, description=f"[green]✔[/]  {stages[4]} ({n_miner})"
        )

        # --- Stage 6: Spec Writer ---
        n_specs = spec_writer.run(graph, state, legacy_dir)
        state.save(legacy_dir)
        progress.update(
            task, advance=1, description=f"[green]✔[/]  {stages[5]} ({n_specs} specs)"
        )

    state.mark_pipeline_complete()
    state.save(legacy_dir)
    state.close()  # release write lock
    graph.close()  # release graph connection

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
    console.print(
        f"\n[bold green]✔ Done.[/] Specs written to [cyan]{legacy_dir / 'specs'}[/]\n"
    )

    return state
