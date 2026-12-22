"""Review of 259a366: each case failed before its fix.
The fake runner or the stand-in program only; no real agent is started."""

from __future__ import annotations

import _thread
import os
import subprocess
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from legacy_alchemy.store import open_store
from legacy_alchemy.workflow.runners import ClaudeCodeRunner, RunRequest

from .helpers import agents, make_project, options

pytestmark = pytest.mark.slow

CHILD = Path(__file__).with_name("kill_child.py")
STAND_IN = Path(__file__).with_name("stand_in_claude.py")
ONE = {"p.py": "def p():\n    return 1\n"}
THREE = {f"m{i}.py": f"def f{i}():\n    return {i}\n" for i in range(3)}


def statuses(report: Any) -> dict[str, str]:
    return {m: p["status"] for m, p in report.modules.items()}


def never(request: RunRequest) -> Any:
    raise AssertionError("no agent may be started")


# 1 --------------------------------------------------------------------------


def test_max_calls_counts_calls_whose_process_was_killed(tmp_path: Path) -> None:
    from legacy_alchemy.workflow.specs import run_specs

    legacy = make_project(tmp_path / "p", ONE)
    log, marker = tmp_path / "calls.log", tmp_path / "unused"
    codes = []
    for _ in range(5):  # the process dies inside every agent call
        done = subprocess.run(
            [sys.executable, str(CHILD), str(legacy), str(log), "every", "p.py"]
            + [str(marker), "2"],
            capture_output=True,
            text=True,
            timeout=300,
        )
        codes.append(done.returncode)
    assert codes == [9, 9, 0, 0, 0], codes
    assert len(log.read_text(encoding="utf-8").splitlines()) == 2
    opts, fake = options(legacy, never)
    report = run_specs(opts)
    assert (report.limit_reached, report.calls, report.max_calls) == (True, 2, 2)
    assert fake.requests == []


def test_a_call_is_counted_before_its_agent_starts(tmp_path: Path) -> None:
    from legacy_alchemy.store.checkpoints import CallBudget
    from legacy_alchemy.workflow.specs import run_specs

    legacy = make_project(tmp_path, ONE)
    seen: list[int] = []

    def analyst(module: str, request: RunRequest) -> None:
        seen.append(CallBudget(legacy / "workflow.db").get("specs-1").calls)

    opts, _ = options(legacy, agents(analyst=analyst))
    run_specs(opts)
    assert seen == [1]


# 2 --------------------------------------------------------------------------


def test_a_plain_run_keeps_the_limit_and_only_a_higher_one_continues(
    tmp_path: Path,
) -> None:
    from legacy_alchemy.workflow.specs import run_specs

    legacy = make_project(tmp_path, THREE)
    opts, fake = options(legacy, agents())
    report = run_specs(replace(opts, max_calls=2))
    assert (report.limit_reached, report.calls, len(fake.requests)) == (True, 2, 2)

    plain, fake = options(legacy, never)
    report = run_specs(plain)  # no --max-calls: the saved limit holds
    assert (report.limit_reached, report.max_calls, fake.requests) == (True, 2, [])

    same, fake = options(legacy, never)
    assert run_specs(replace(same, max_calls=2)).limit_reached
    assert fake.requests == []

    higher, fake = options(legacy, agents())
    report = run_specs(replace(higher, max_calls=3))
    assert (report.limit_reached, report.calls, len(fake.requests)) == (True, 3, 1)

    plain, fake = options(legacy, agents())
    assert run_specs(plain).max_calls == 3  # the raised limit is saved too
    assert fake.requests == []


def test_the_run_command_says_how_to_raise_the_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from click.testing import CliRunner

    import legacy_alchemy.cli as cli
    from legacy_alchemy.workflow.specs import run_specs

    legacy = make_project(tmp_path, THREE)
    opts, _ = options(legacy, agents())
    run_specs(replace(opts, max_calls=2))

    def fake_options(legacy_dir: Path, *args: Any) -> Any:
        given, _ = options(legacy_dir, never)
        return replace(given, max_calls=args[4] if len(args) > 4 else None)

    monkeypatch.setattr(cli, "_workflow_options", fake_options)
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(cli.main, ["run", "--yes"])
    assert result.exit_code == 0, result.output
    text = " ".join(result.output.split())
    assert "this run's limit of 2 agent calls" in text
    assert "legacy-alchemy run keeps this limit" in text
    assert "legacy-alchemy run --max-calls N with N higher than 2" in text


# 3 --------------------------------------------------------------------------


def alive(pid: int) -> bool:
    if sys.platform == "win32":
        out = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
            capture_output=True,
            text=True,
            check=False,
        ).stdout
        return str(pid) in out.split()
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_ctrl_c_stops_the_agents_and_starts_no_new_ones(tmp_path: Path) -> None:
    from legacy_alchemy.workflow.specs import run_specs

    legacy = make_project(tmp_path / "p", THREE)
    folder = tmp_path / "pids"  # one file per started agent
    folder.mkdir()
    env = {**os.environ, "STAND_IN_MODE": "hang_child", "STAND_IN_PIDS": str(folder)}
    runner = ClaudeCodeRunner((sys.executable, str(STAND_IN)), env=env)
    opts, _ = options(legacy, never, workers=2)
    # a stand-in that is not stopped would end at this time limit
    opts = replace(opts, runner=runner, timeout_s=40.0)

    def agents_started() -> list[str]:
        return sorted(f.read_text("utf-8") for f in folder.glob("*.pids"))

    pressed: list[float] = []

    def press_ctrl_c() -> None:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if len(agents_started()) >= 2:
                pressed.append(time.monotonic())
                _thread.interrupt_main()
                return
            time.sleep(0.05)

    presser = threading.Thread(target=press_ctrl_c, daemon=True)
    presser.start()
    with pytest.raises(KeyboardInterrupt):
        run_specs(opts)
    stopped = time.monotonic()
    presser.join()
    assert pressed, "the two agents did not start"
    assert stopped - pressed[0] < 15  # not after the agents' time limit
    lines = agents_started()
    assert len(lines) == 2  # the two running agents, and no new one
    left = [int(p) for line in lines for p in line.split()]
    deadline = time.monotonic() + 10
    while any(alive(p) for p in left) and time.monotonic() < deadline:
        time.sleep(0.2)
    assert [p for p in left if alive(p)] == []
    time.sleep(1)
    assert len(agents_started()) == 2

    # a stopped call is neither a failure nor lost: the next run does it
    opts, fake = options(legacy, agents())
    report = run_specs(opts)
    assert set(statuses(report).values()) == {"accepted"}
    assert all(p["invalid"] == 0 for p in report.modules.values())


# 4 --------------------------------------------------------------------------


def test_approve_sees_a_change_in_a_given_file_no_rule_cites(tmp_path: Path) -> None:
    from legacy_alchemy.workflow.specs import approve_specs, run_specs

    legacy = make_project(tmp_path)  # c.py and d.py are a call cycle
    opts, _ = options(legacy, agents())
    run_specs(opts)
    with open_store(legacy / "state.db", backup=False) as store:
        spec = store.specs.for_module(1, "c.py")[-1]
        assert {c.path for c in store.specs.citations(spec.id)} == {"c.py"}
    (tmp_path / "src" / "d.py").write_text(
        "import c\n\n\ndef d():\n    return 3\n", encoding="utf-8"
    )
    report = approve_specs(opts, approve=True, author="a", reason="r")
    assert report.approval is not None
    assert "c.py" in report.approval["stale"]
    assert "c.py" not in report.approval["decided"]


def test_a_new_plan_redoes_a_spec_whose_given_file_changed(tmp_path: Path) -> None:
    from legacy_alchemy.workflow.specs import approve_specs, run_specs

    legacy = make_project(tmp_path)
    opts, _ = options(legacy, agents())
    run_specs(opts)
    approve_specs(opts, approve=True, author="a", reason="r")
    (tmp_path / "src" / "d.py").write_text(
        "import c\n\n\ndef d():\n    return 3\n", encoding="utf-8"
    )
    log: list[tuple[str, str]] = []
    again, _ = options(legacy, agents(log=log))
    run_specs(again)
    assert "c.py" in {m for _r, m in log}


def test_a_given_file_changed_during_the_call_is_not_saved(tmp_path: Path) -> None:
    from legacy_alchemy.workflow.specs import run_specs

    legacy = make_project(tmp_path)
    src = tmp_path / "src"
    changed: list[str] = []

    def analyst(module: str, request: RunRequest) -> None:
        if module == "c.py" and not changed:
            (src / "d.py").write_text(
                "import c\n\n\ndef d():\n    return 4\n", encoding="utf-8"
            )
            changed.append(module)

    opts, _ = options(legacy, agents(analyst=analyst), workers=1)
    report = run_specs(opts)
    assert report.modules["c.py"]["stale"] == 1
    assert report.modules["c.py"]["status"] == "accepted"
