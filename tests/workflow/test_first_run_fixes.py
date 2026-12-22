"""Fixes after the first real run (3 CardDemo programs). Fake runner only."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from legacy_alchemy.store import open_store

from .helpers import agents, make_project, options

pytestmark = pytest.mark.slow

#: two modules with no dependency between them: one wave, queued together
TWO = {"p.py": "def p():\n    return 1\n", "q.py": "def q():\n    return 2\n"}


def at(stamp: str | None) -> datetime:
    assert stamp is not None
    return datetime.fromisoformat(stamp)


def test_the_agent_start_is_recorded_apart_from_the_queue(tmp_path: Path) -> None:
    from legacy_alchemy.workflow.specs import run_specs

    legacy = make_project(tmp_path, TWO)
    opts, _ = options(legacy, agents(), workers=1, delay_s=0.3)
    run_specs(opts)
    with open_store(legacy / "state.db", backup=False) as store:
        runs = store.runs.for_project(1, agent="analyst")
    first, second = sorted(runs, key=lambda r: r.id)
    # both were queued at once; the second agent started after the first ended
    assert at(second.started_at) < at(first.finished_at)
    assert at(first.finished_at) <= at(second.agent_started_at)
    for run in runs:
        assert at(run.started_at) <= at(run.agent_started_at)
        took = at(run.finished_at) - at(run.agent_started_at)
        assert took.total_seconds() >= 0.3  # the agent's own time, not the wait


def test_a_repeated_call_records_its_own_start(tmp_path: Path) -> None:
    ticks = iter(f"2026-01-01T00:00:0{n}+00:00" for n in range(10))
    from legacy_alchemy.store.sqlite import SqliteStore

    with SqliteStore.open(":memory:", clock=lambda: next(ticks)) as store:
        project = store.projects.create("demo", str(tmp_path))
        run = store.runs.start(project.id, "analyst", "c", {})
        assert run.agent_started_at is None  # queued, no agent yet
        store.runs.agent_started(run.id)
        store.runs.agent_started(run.id)  # made again after a kill
        got = store.runs.get(run.id)
        assert got is not None
        # ticks: 0 the project, 1 the queued run, 2 and 3 the two starts
        assert (got.started_at, got.agent_started_at) == (
            "2026-01-01T00:00:01+00:00",
            "2026-01-01T00:00:03+00:00",
        )
