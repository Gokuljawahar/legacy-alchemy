"""Orchestrator — drives the full Legacy Alchemy pipeline.

Pipeline stages:
  1. Scan      — discover source files, build FileNode list
  2. Graph     — build dependency graph, persist to .legacy-alchemy/state.db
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
from legacy_alchemy.core.model import Diagnostic
from legacy_alchemy.services.indexing import index_project, parse_problem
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

    stages = [
        "Indexing source files",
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

        # --- Stage 1: Index ---
        # The index in SQLite answers every read. MigrationState writes to the
        # same file, so commit its work before the store takes the write lock.
        state.save(legacy_dir)
        with open_store(legacy_dir / DB_FILE) as store:
            report = index_project(store, source_root, project_root=legacy_dir.parent)
            files = store.files.for_project(report.project_id)
        problems = {
            f.path: p
            for f in files
            if (p := parse_problem([Diagnostic.from_dict(d) for d in f.diagnostics]))
        }
        not_parsed = Counter(
            p.removeprefix("not parsed: ")
            for p in problems.values()
            if p.startswith("not parsed: ")
        )
        progress.update(
            task,
            advance=1,
            description=f"[green]✔[/]  {stages[0]} ({len(files)} files)",
        )

        if not files:
            console.print("[yellow]No supported source files found.[/]")
            state.mark_pipeline_failed()
            state.save(legacy_dir)
            return state

        # --- Stage 2: Graph (resolved during indexing) ---
        progress.update(task, advance=1, description=f"[green]✔[/]  {stages[1]}")

        # --- Stage 3: Register ---
        paths = [f.path for f in files]
        state.remove_missing(set(paths))
        state.register_modules(paths, {f.path: f.language for f in files})
        # `ask` says a partial file's symbols are unknown, not absent.
        state.set_partial_files(problems)
        state.save(legacy_dir)
        progress.update(
            task,
            advance=1,
            description=f"[green]✔[/]  {stages[2]} ({len(files)} modules)",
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
    for problem, count in not_parsed.most_common():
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
