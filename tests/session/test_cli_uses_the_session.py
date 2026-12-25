"""`run`, `approve` and `status` go through the session engine."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner

import legacy_alchemy.cli as cli
from legacy_alchemy.session.engine import Session
from legacy_alchemy.workflow.runners import FakeRunner, RunRequest
from legacy_alchemy.workflow.stages.specs import Options
from tests.workflow.helpers import agents, make_project


def _invoke(*args: str, **kwargs: Any) -> Any:
    return CliRunner().invoke(cli.main, list(args), **kwargs)


@pytest.fixture
def runner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeRunner:
    make_project(tmp_path, {"base.tl": "def b\n"})
    monkeypatch.chdir(tmp_path)
    fake = FakeRunner(agents())
    monkeypatch.setattr(
        cli, "_workflow_options", lambda legacy, *_: Options(legacy, fake)
    )
    return fake


def test_run_and_approve(runner: FakeRunner) -> None:
    asked = _invoke("run", input="y\n")
    assert asked.exit_code == 0, asked.output
    assert "1 module, at most 8 calls" in " ".join(asked.output.split())
    assert "Specs wait for approval" in asked.output
    done = _invoke("approve", "--author", "me", "--reason", "read them")
    assert done.exit_code == 0, done.output
    assert "1 of 1 modules accepted" in _invoke("status").output
    again = _invoke("run")
    assert again.exit_code == 0 and "approved and current" in again.output
    assert len(runner.requests) == 2


def test_ctrl_c_stops_the_agents_and_exits_130(
    runner: FakeRunner, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = runner.run

    started = threading.Event()

    def held(request: RunRequest) -> Any:
        started.set()
        assert runner.stopped.wait(20)
        return run(request)

    monkeypatch.setattr(runner, "run", held)
    wait = Session.wait
    pressed: list[int] = []

    def press_once(self: Session, timeout: float | None = None) -> bool:
        if not pressed:
            pressed.append(1)
            assert started.wait(20)
            raise KeyboardInterrupt
        return wait(self, timeout)

    monkeypatch.setattr(Session, "wait", press_once)
    result = _invoke("run", "--yes")
    assert result.exit_code == 130, result.output
    assert "Stopped." in result.output
    assert runner.stopped.is_set()
