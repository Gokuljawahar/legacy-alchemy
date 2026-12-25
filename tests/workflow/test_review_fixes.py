"""Review of 7eb8421 and 396dec6: each case failed before its fix.
All with the fake runner; no real agent is started."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from legacy_alchemy.store import open_store
from legacy_alchemy.workflow.runners import (
    RunnerError,
    RunnerTimeout,
    RunRequest,
    Usage,
)

from .helpers import agents, make_project, options, payload

pytestmark = pytest.mark.slow

ONE = {"p.tl": "def p\n# 1\n"}


def statuses(report: Any) -> dict[str, str]:
    return {m: p["status"] for m, p in report.modules.items()}


def never(request: RunRequest) -> Any:
    raise AssertionError("no agent may be started")


# 1 --------------------------------------------------------------------------


def test_approve_with_nothing_waiting_starts_no_agent(tmp_path: Path) -> None:
    from legacy_alchemy.workflow.specs import NothingToApprove, approve_specs

    legacy = make_project(tmp_path, ONE)
    opts, fake = options(legacy, never)
    with pytest.raises(NothingToApprove):
        approve_specs(opts, approve=True, author="a", reason="r")
    assert fake.requests == []
    with open_store(legacy / "state.db", backup=False) as store:
        assert store.runs.for_project(1) == []


def test_the_approve_command_exits_1_when_nothing_waits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from click.testing import CliRunner

    from legacy_alchemy.cli import main

    legacy = make_project(tmp_path, ONE)
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(main, ["approve", "--author", "a", "--reason", "r"])
    assert result.exit_code == 1
    assert "Nothing waits for approval" in result.output
    with open_store(legacy / "state.db", backup=False) as store:
        assert store.runs.for_project(1) == []


# 2 --------------------------------------------------------------------------

HOLDER = """
import sys, time
from pathlib import Path
from legacy_alchemy.workflow.lock import project_lock
with project_lock(Path(sys.argv[1])):
    print("locked", flush=True)
    time.sleep(120)
"""


def hold_lock(legacy: Path) -> subprocess.Popen[str]:
    # In a virtual environment on Windows, sys.executable only starts the real
    # Python as a child: killing it returns before the child lets go of the lock.
    python = getattr(sys, "_base_executable", sys.executable)
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}
    proc = subprocess.Popen(
        [python, "-c", HOLDER, str(legacy)], stdout=subprocess.PIPE, text=True, env=env
    )
    assert proc.stdout is not None and proc.stdout.readline().strip() == "locked"
    return proc


def test_a_second_run_or_approve_stops_while_one_works(tmp_path: Path) -> None:
    from legacy_alchemy.workflow.lock import RunLocked
    from legacy_alchemy.workflow.specs import approve_specs, run_specs

    legacy = make_project(tmp_path, ONE)
    holder = hold_lock(legacy)
    try:
        opts, fake = options(legacy, never)
        with pytest.raises(RunLocked, match=r"\(process \d+\)"):
            run_specs(opts)
        with pytest.raises(RunLocked):
            approve_specs(opts, approve=True, author="a", reason="r")
        assert fake.requests == []
    finally:
        holder.kill()
        holder.wait()
    # the OS released the lock when the holder died
    opts, _ = options(legacy, agents())
    assert statuses(run_specs(opts)) == {"p.tl": "accepted"}


def test_the_run_command_explains_the_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from click.testing import CliRunner

    from legacy_alchemy.cli import main

    legacy = make_project(tmp_path, ONE)
    holder = hold_lock(legacy)
    try:
        monkeypatch.chdir(tmp_path)
        result = CliRunner().invoke(main, ["run", "--yes"])
        assert result.exit_code == 1
        assert "another `legacy-alchemy run` or `approve`" in result.output
    finally:
        holder.kill()
        holder.wait()


# 3 --------------------------------------------------------------------------


def test_a_failing_review_repeats_only_the_review(tmp_path: Path) -> None:
    from legacy_alchemy.workflow.specs import run_specs

    legacy = make_project(tmp_path, ONE)
    log: list[tuple[str, str]] = []
    failures = iter([RunnerTimeout("no result within 600 s"), RunnerError("exit 1")])

    def reviewer(module: str, request: RunRequest) -> Any:
        error = next(failures, None)
        if error is not None:
            raise error
        return None

    opts, _ = options(legacy, agents(reviewer=reviewer, log=log))
    assert statuses(run_specs(opts)) == {"p.tl": "accepted"}
    assert log == [("analyst", "p.tl")] + [("reviewer", "p.tl")] * 3
    with open_store(legacy / "state.db", backup=False) as store:
        assert len(store.specs.for_module(1, "p.tl")) == 1


# 4 --------------------------------------------------------------------------


def test_a_failed_call_records_the_usage_it_reported(tmp_path: Path) -> None:
    from legacy_alchemy.workflow.specs import run_specs

    legacy = make_project(tmp_path, ONE)
    failures = iter(
        [
            RunnerError("budget reached", Usage(input_tokens=900, cost_usd=0.5)),
            RunnerTimeout("no result within 600 s"),
        ]
    )

    def analyst(module: str, request: RunRequest) -> Any:
        error = next(failures, None)
        if error is not None:
            raise error
        return None

    opts, _ = options(legacy, agents(analyst=analyst))
    run_specs(opts)
    with open_store(legacy / "state.db", backup=False) as store:
        costs = [
            (c.agent, c.input_tokens, c.output_tokens, c.cost_usd)
            for c in store.specs.costs(1)
        ]
    assert costs[:2] == [
        ("analyst", 900, None, 0.5),  # what the failed call reported
        ("analyst", None, None, None),  # a timeout reports nothing: NULL, never 0
    ]
    assert len(costs) == 4  # every call has a row


# 5 --------------------------------------------------------------------------


def test_a_file_deleted_during_the_run_needs_a_human_and_the_rest_go_on(
    tmp_path: Path,
) -> None:
    from legacy_alchemy.workflow.specs import run_specs

    legacy = make_project(tmp_path)
    src = tmp_path / "src"

    def analyst(module: str, request: RunRequest) -> Any:
        if module == "base.tl":
            (src / "e.tl").unlink()  # not dispatched yet: its context is gone
            (src / "base.tl").unlink()  # the module the agent is working on
        return None

    opts, _ = options(legacy, agents(analyst=analyst), workers=1)
    report = run_specs(opts)
    got = statuses(report)
    assert got["base.tl"] == "needs_human"
    assert "missing" in report.modules["base.tl"]["reason"]
    assert got["e.tl"] == "needs_human"
    assert got["a.tl"] == "waiting"  # depends on base.tl
    assert got["c.tl"] == got["d.tl"] == "accepted"


def test_a_file_deleted_before_the_run_is_no_longer_a_module(tmp_path: Path) -> None:
    from legacy_alchemy.workflow.specs import run_specs

    legacy = make_project(tmp_path, {**ONE, "q.tl": "def q\n# 2\n"})
    (tmp_path / "src" / "q.tl").unlink()  # after analyze, before run
    opts, _ = options(legacy, agents())
    assert statuses(run_specs(opts)) == {"p.tl": "accepted"}


# 6 --------------------------------------------------------------------------


def test_approve_does_not_approve_a_spec_whose_source_changed(tmp_path: Path) -> None:
    from legacy_alchemy.workflow.specs import approve_specs, run_specs

    legacy = make_project(tmp_path, {**ONE, "q.tl": "def q\n# 2\n"})
    opts, _ = options(legacy, agents())
    assert run_specs(opts).awaiting_approval is not None
    (tmp_path / "src" / "q.tl").write_text("def q\n# 3\n", encoding="utf-8")
    report = approve_specs(opts, approve=True, author="a", reason="r")
    assert report.approval is not None
    assert (report.approval["decided"], report.approval["stale"]) == (
        ["p.tl"],
        ["q.tl"],
    )
    with open_store(legacy / "state.db", backup=False) as store:
        assert {s.module_path: s.status for s in store.specs.for_project(1)} == {
            "p.tl": "approved",
            "q.tl": "stale",
        }


# 7 --------------------------------------------------------------------------


def test_a_new_run_makes_a_new_plan_and_keeps_current_specs(tmp_path: Path) -> None:
    from legacy_alchemy.workflow.specs import approve_specs, run_specs

    legacy = make_project(tmp_path)
    opts, _ = options(legacy, agents())
    run_specs(opts)
    approve_specs(opts, approve=True, author="a", reason="r")

    src = tmp_path / "src"
    (src / "a.tl").write_text("def a\ncall b\n# 1\n", encoding="utf-8")
    (src / "f.tl").write_text("def f\n# 6\n", encoding="utf-8")
    log: list[tuple[str, str]] = []
    opts, _ = options(legacy, agents(log=log))
    report = run_specs(opts)
    assert report.thread == "specs-2"
    assert set(statuses(report).values()) == {"accepted"}
    assert "f.tl" in report.modules
    assert sorted({m for _r, m in log}) == ["a.tl", "f.tl"]  # only these called
    with open_store(legacy / "state.db", backup=False) as store:
        by = {s.module_path: s.status for s in store.specs.for_project(1)}
        assert by["base.tl"] == "approved"  # kept, no agent call
        assert [s.status for s in store.specs.for_module(1, "a.tl")] == [
            "stale",
            "accepted",
        ]


def test_a_new_run_tries_needs_human_modules_again(tmp_path: Path) -> None:
    from legacy_alchemy.workflow.specs import approve_specs, run_specs

    legacy = make_project(tmp_path, ONE)
    bad, _ = options(legacy, agents(analyst=lambda m, r: {"purpose": ""}))
    assert statuses(run_specs(bad)) == {"p.tl": "needs_human"}
    approve_specs(bad, approve=True, author="a", reason="r")
    good, _ = options(legacy, agents())
    assert statuses(run_specs(good)) == {"p.tl": "accepted"}


def test_after_reject_the_specs_are_redone_with_the_reason(tmp_path: Path) -> None:
    from legacy_alchemy.workflow.specs import approve_specs, run_specs

    legacy = make_project(tmp_path, ONE)
    opts, _ = options(legacy, agents())
    run_specs(opts)
    approve_specs(opts, approve=False, author="gokul", reason="too vague")
    feedback: list[Any] = []

    def analyst(module: str, request: RunRequest) -> None:
        feedback.append(payload(request)["context"].get("feedback"))

    again, _ = options(legacy, agents(analyst=analyst))
    assert statuses(run_specs(again)) == {"p.tl": "accepted"}
    assert feedback == [["Rejected at approval by gokul: too vague"]]


# 8 --------------------------------------------------------------------------


def test_langsmith_sees_tracing_off(monkeypatch: pytest.MonkeyPatch) -> None:
    from langsmith import utils

    from legacy_alchemy.workflow.specs import TRACING_VARIABLES, tracing_off

    for name in TRACING_VARIABLES:
        monkeypatch.setenv(name, "true")
    monkeypatch.delenv("LEGACY_ALCHEMY_TRACING", raising=False)
    utils.get_env_var.cache_clear()
    assert utils.tracing_is_enabled() is True  # what the user's settings say
    tracing_off()
    assert utils.tracing_is_enabled() is False


def test_tracing_is_off_inside_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from langsmith import utils

    from legacy_alchemy.workflow.specs import run_specs

    monkeypatch.setenv("LANGSMITH_TRACING_V2", "true")
    monkeypatch.delenv("LEGACY_ALCHEMY_TRACING", raising=False)
    utils.get_env_var.cache_clear()
    seen: list[Any] = []

    def analyst(module: str, request: RunRequest) -> None:
        seen.append(utils.tracing_is_enabled())

    legacy = make_project(tmp_path, ONE)
    opts, _ = options(legacy, agents(analyst=analyst))
    run_specs(opts)
    assert seen == [False]


# --max-calls ----------------------------------------------------------------


def test_max_calls_stops_cleanly_and_holds_across_a_resume(tmp_path: Path) -> None:
    from dataclasses import replace

    from legacy_alchemy.workflow.specs import run_specs

    files = {f"m{i}.tl": f"def f{i}\n# {i}\n" for i in range(3)}
    legacy = make_project(tmp_path, files)
    opts, fake = options(legacy, agents())
    report = run_specs(replace(opts, max_calls=4))
    assert report.limit_reached and report.awaiting_approval is None
    assert (report.calls, len(fake.requests)) == (4, 4)

    # resumed with the same limit: the count is kept, no call is made
    again, fake2 = options(legacy, agents())
    report = run_specs(replace(again, max_calls=4))
    assert report.limit_reached and fake2.requests == []

    # a higher limit continues where it stopped, repeating nothing
    more, fake3 = options(legacy, agents())
    report = run_specs(replace(more, max_calls=20))
    assert set(statuses(report).values()) == {"accepted"}
    assert (report.calls, len(fake3.requests)) == (6, 2)
    assert report.awaiting_approval is not None


def test_the_worst_case_per_module_is_eight_calls() -> None:
    from legacy_alchemy.workflow.specs import (
        MAX_CALLS_PER_MODULE,
        _advance,
        _new_progress,
    )

    # 2 source changes, invalid spec, saved, invalid review, rejected,
    # saved, rejected again: 8 calls, the last one final
    p = _new_progress()
    for outcome in (
        {"outcome": "stale"},
        {"outcome": "stale"},
        {"outcome": "invalid"},
        {"outcome": "saved", "spec_id": 1},
        {"outcome": "invalid", "spec_id": 1},
        {"outcome": "rejected", "spec_id": 1},
        {"outcome": "saved", "spec_id": 2},
    ):
        p = _advance(p, outcome)
        assert p["status"] not in ("accepted", "needs_human")
    p = _advance(p, {"outcome": "rejected", "spec_id": 2})
    assert p["status"] == "needs_human"
    assert MAX_CALLS_PER_MODULE == 8
