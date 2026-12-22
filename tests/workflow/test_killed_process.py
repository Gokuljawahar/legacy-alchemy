"""A process killed midway resumes without repeating finished modules (R6.3),
including a kill between saving a spec and writing the checkpoint.

The workflow runs in a child process (kill_child.py) that dies with
os._exit, as a crash or a closed laptop would; a second process resumes it.
One worker makes the order of agent calls deterministic.
"""

from __future__ import annotations

import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

from legacy_alchemy.store import open_store

from .helpers import make_project

pytestmark = pytest.mark.slow

CHILD = Path(__file__).with_name("kill_child.py")


def run_child(
    legacy: Path, log: Path, mode: str, module: str, marker: Path
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CHILD), str(legacy), str(log), mode, module, str(marker)],
        capture_output=True,
        text=True,
        timeout=300,
    )


def calls(log: Path) -> Counter[tuple[str, str]]:
    lines = log.read_text(encoding="utf-8").splitlines()
    return Counter((line.split()[0], line.split()[1]) for line in lines)


def test_a_process_killed_during_an_agent_call_resumes(tmp_path: Path) -> None:
    legacy = make_project(tmp_path / "p")
    log, marker = tmp_path / "calls.log", tmp_path / "killed"
    first = run_child(legacy, log, "during", "a.py", marker)
    assert first.returncode == 9, first.stderr
    done_before = calls(log)
    # base, c and d were finished before the kill
    for m in ("base.py", "c.py", "d.py"):
        assert done_before[("reviewer", m)] == 1

    second = run_child(legacy, log, "none", "", marker)
    assert second.returncode == 0, second.stderr
    assert set(json.loads(second.stdout).values()) == {"accepted"}
    total = calls(log)
    for m in ("base.py", "c.py", "d.py", "e.py"):
        assert (total[("analyst", m)], total[("reviewer", m)]) == (1, 1), m
    # only the call that died is made again
    assert (total[("analyst", "a.py")], total[("reviewer", "a.py")]) == (2, 1)


def test_a_kill_after_saving_a_spec_neither_repeats_nor_adds_an_attempt(
    tmp_path: Path,
) -> None:
    legacy = make_project(tmp_path / "p")
    log, marker = tmp_path / "calls.log", tmp_path / "killed"
    first = run_child(legacy, log, "after_save", "base.py", marker)
    assert first.returncode == 9, first.stderr
    with open_store(legacy / "state.db", backup=False) as store:
        assert len(store.specs.for_module(1, "base.py")) == 1  # saved before the kill

    second = run_child(legacy, log, "none", "", marker)
    assert second.returncode == 0, second.stderr
    assert set(json.loads(second.stdout).values()) == {"accepted"}
    total = calls(log)
    assert total[("analyst", "base.py")] == 1  # the saved run was read back
    with open_store(legacy / "state.db", backup=False) as store:
        [spec] = store.specs.for_module(1, "base.py")
        assert (spec.attempt, spec.status) == (1, "accepted")
        analyst_runs = [
            r
            for r in store.runs.for_project(1, agent="analyst")
            if r.input.get("module_path") == "base.py"
        ]
        assert len(analyst_runs) == 1
