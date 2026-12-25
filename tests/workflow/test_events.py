"""What a run reports while it works (docs/kiro, prompt 03)."""

from __future__ import annotations

import threading
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner

from legacy_alchemy import cli
from legacy_alchemy.store import open_store
from legacy_alchemy.workflow import run
from legacy_alchemy.workflow.events import (
    AgentFinished,
    AgentStarted,
    Event,
    GateReached,
    LimitReached,
    ModuleDone,
    OutputRejected,
    ReviewDone,
    RunStarted,
    RunStopped,
    WaveStarted,
)
from legacy_alchemy.workflow.run import run_specs
from legacy_alchemy.workflow.runners import FakeRunner, RunRequest, Usage
from legacy_alchemy.workflow.stages.specs import Options

from .helpers import agents, make_project, options

ONE = {"base.tl": "def b\n"}
TWO = {"a.tl": "def a\n", "b.tl": "def b\n"}


def _watched(opts: Options) -> tuple[Options, list[Event]]:
    seen: list[Event] = []
    return replace(opts, on_event=seen.append), seen


def _names(events: list[Event]) -> list[str]:
    return [type(e).__name__ for e in events]


def test_one_accepted_module(tmp_path: Path) -> None:
    legacy = make_project(tmp_path, ONE)
    usage = Usage(input_tokens=10, output_tokens=2, cost_usd=0.5, model="m")
    runner = FakeRunner(agents(), usage=usage)
    opts, seen = _watched(Options(legacy_dir=legacy, runner=runner))
    run_specs(opts)
    assert _names(seen) == [
        "RunStarted",
        "WaveStarted",
        "AgentStarted",
        "AgentFinished",
        "AgentStarted",
        "AgentFinished",
        "ReviewDone",
        "ModuleDone",
        "GateReached",
    ]
    assert {e.thread for e in seen} == {"specs-1"}
    begin, wave, analyst, finished, reviewer, _, review, done, gate = seen
    assert isinstance(begin, RunStarted) and (begin.modules, begin.waves) == (1, 1)
    assert isinstance(wave, WaveStarted) and (wave.number, wave.of) == (1, 1)
    assert isinstance(analyst, AgentStarted) and isinstance(reviewer, AgentStarted)
    assert (analyst.role, reviewer.role) == ("analyst", "reviewer")
    assert isinstance(finished, AgentFinished)
    assert finished.run_id == analyst.run_id
    assert (finished.outcome, finished.usage) == ("saved", usage)
    assert finished.seconds >= 0
    assert isinstance(review, ReviewDone) and review.verdict == "accept"
    assert isinstance(done, ModuleDone)
    assert (done.module, done.status) == ("base.tl", "accepted")
    assert isinstance(gate, GateReached) and gate.accepted == ("base.tl",)


def test_an_agent_is_finished_only_when_its_result_is_committed(
    tmp_path: Path,
) -> None:
    """Otherwise the screen shows something that a crash takes back."""
    legacy = make_project(tmp_path, ONE)
    states: list[str] = []

    def look(event: Event) -> None:
        if isinstance(event, AgentFinished):
            with open_store(legacy / "state.db", backup=False) as store:
                run = store.runs.get(event.run_id)
                assert run is not None
                states.append(run.status)

    opts, _ = options(legacy, agents())
    run_specs(replace(opts, on_event=look))
    assert states == ["succeeded", "succeeded"]


def test_a_module_rejected_once(tmp_path: Path) -> None:
    legacy = make_project(tmp_path, ONE)
    reviews: list[str] = []

    def reviewer(module: str, _request: RunRequest) -> Any:
        reviews.append(module)
        if len(reviews) == 1:
            finding = {"field": "purpose", "problem": "too vague"}
            return {"verdict": "reject", "findings": [finding]}
        return None

    opts, seen = _watched(options(legacy, agents(reviewer=reviewer))[0])
    run_specs(opts)
    found = [e for e in seen if isinstance(e, ReviewDone)]
    assert [e.verdict for e in found] == ["reject", "accept"]
    assert "too vague" in found[0].findings[0]
    assert [e.status for e in seen if isinstance(e, ModuleDone)] == ["accepted"]


def test_invalid_output_until_a_person_is_needed(tmp_path: Path) -> None:
    legacy = make_project(tmp_path, ONE)
    respond = agents(analyst=lambda _m, _r: {"purpose": ""})
    opts, seen = _watched(options(legacy, respond)[0])
    run_specs(opts)
    rejected = [e for e in seen if isinstance(e, OutputRejected)]
    assert len(rejected) == 3 and all(e.errors for e in rejected)
    [done] = [e for e in seen if isinstance(e, ModuleDone)]
    assert (done.status, done.reason) == ("needs_human", "3 invalid outputs")


def test_modules_that_wait_for_a_person_are_reported(tmp_path: Path) -> None:
    legacy = make_project(tmp_path, {"base.tl": "def b\n", "a.tl": "def a\ncall b\n"})
    respond = agents(analyst=lambda _m, _r: {"purpose": ""})
    opts, seen = _watched(options(legacy, respond)[0])
    run_specs(opts)
    done = {e.module: e for e in seen if isinstance(e, ModuleDone)}
    assert done["a.tl"].status == "waiting"
    assert "base.tl" in done["a.tl"].reason


def test_two_agents_are_seen_working_at_once(tmp_path: Path) -> None:
    legacy = make_project(tmp_path, TWO)
    both = threading.Barrier(2, timeout=20)

    def analyst(_module: str, _request: RunRequest) -> None:
        both.wait()

    opts, seen = _watched(options(legacy, agents(analyst=analyst))[0])
    run_specs(opts)
    first_end = _names(seen).index("AgentFinished")
    started = [e for e in seen[:first_end] if isinstance(e, AgentStarted)]
    assert {e.module for e in started} == {"a.tl", "b.tl"}


def test_waves_are_numbered_and_kept_specs_counted(tmp_path: Path) -> None:
    legacy = make_project(tmp_path, {"base.tl": "def b\n", "a.tl": "def a\ncall b\n"})
    opts, seen = _watched(options(legacy, agents())[0])
    run_specs(opts)
    waves = [(e.number, e.of, e.modules) for e in seen if isinstance(e, WaveStarted)]
    assert waves == [(1, 2, 1), (2, 2, 1)]
    [begin] = [e for e in seen if isinstance(e, RunStarted)]
    assert (begin.modules, begin.done) == (2, 0)


def test_the_call_limit_and_going_on(tmp_path: Path) -> None:
    legacy = make_project(tmp_path, ONE)
    base, _ = options(legacy, agents())
    opts, seen = _watched(replace(base, max_calls=1))
    run_specs(opts)
    last = seen[-1]
    assert isinstance(last, LimitReached) and (last.calls, last.max_calls) == (1, 1)

    opts, seen = _watched(replace(base, max_calls=5))
    run_specs(opts)
    assert isinstance(seen[0], RunStarted) and isinstance(seen[-1], GateReached)
    assert [e.role for e in seen if isinstance(e, AgentStarted)] == ["reviewer"]


def test_a_failing_watcher_changes_nothing(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    legacy = make_project(tmp_path, TWO)

    def broken(_event: Event) -> None:
        raise ValueError("the screen is broken")

    opts, fake = options(legacy, agents())
    report = run_specs(replace(opts, on_event=broken))
    assert {p["status"] for p in report.modules.values()} == {"accepted"}
    assert len(fake.requests) == 4
    assert "the screen is broken" in caplog.text


def test_a_stop_from_outside_is_like_ctrl_c(tmp_path: Path) -> None:
    legacy = make_project(tmp_path, TWO)
    stop = threading.Event()
    working = threading.Barrier(2, timeout=20)

    class Stoppable(FakeRunner):
        """Agents that work until they are stopped, as real ones do."""

        def run(self, request: RunRequest) -> Any:
            working.wait()
            stop.set()
            assert self.stopped.wait(20)
            return super().run(request)  # raises RunnerStopped

    opts, seen = _watched(Options(legacy_dir=legacy, runner=Stoppable(agents())))
    report = run_specs(opts, stop=stop)
    assert report.stopped
    assert isinstance(seen[-1], RunStopped)
    assert "AgentFinished" not in _names(seen)

    log: list[tuple[str, str]] = []
    again, _ = options(legacy, agents(log=log))
    report = run_specs(again)
    assert not report.stopped
    assert sorted(log) == sorted((r, m) for m in TWO for r in ("analyst", "reviewer"))
    assert all(p["invalid"] == 0 for p in report.modules.values())


def test_run_prints_what_happens(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_project(tmp_path, ONE)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        "legacy_alchemy.workflow.runners.ClaudeCodeRunner",
        lambda model=None: FakeRunner(agents()),
    )
    result = CliRunner().invoke(cli.main, ["run", "--yes"])
    assert result.exit_code == 0, result.output
    lines = [" ".join(line.split()) for line in result.output.splitlines()]
    order = [
        lines.index("Wave 1 of 1: 1 module"),
        lines.index("● base.tl Analyst"),
        lines.index("● base.tl Reviewer"),
        lines.index("✓ base.tl accepted"),
    ]
    assert order == sorted(order)


def test_ctrl_c_between_two_waits_still_stops_the_agents(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ctrl+C can arrive at any point of the waiting loop, not only in a wait."""
    runner = FakeRunner(agents())

    class Graph:
        def invoke(self, _payload: Any, _config: Any) -> None:
            assert runner.stopped.wait(10)

    class Pressed(threading.Thread):
        checks = 0

        def is_alive(self) -> bool:
            Pressed.checks += 1
            if Pressed.checks == 2:
                raise KeyboardInterrupt
            return super().is_alive()

    monkeypatch.setattr(run.threading, "Thread", Pressed)
    stop = threading.Event()
    with pytest.raises(KeyboardInterrupt):
        run._invoke(Graph(), {}, {}, runner, stop)
    assert stop.is_set() and runner.stopped.is_set()
