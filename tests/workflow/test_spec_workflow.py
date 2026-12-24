"""The LangGraph spec workflow (task 17) with the fake runner only."""

from __future__ import annotations

import socket
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from legacy_alchemy.store import open_store
from legacy_alchemy.workflow.runners import RunRequest
from legacy_alchemy.workflow.specs import approve_specs, run_specs

from .helpers import agents, make_project, options, payload

pytestmark = pytest.mark.slow


def statuses(report: Any) -> dict[str, str]:
    return {m: p["status"] for m, p in report.modules.items()}


def test_every_module_is_specified_dependencies_first(tmp_path: Path) -> None:
    legacy = make_project(tmp_path)
    log: list[tuple[str, str]] = []
    opts, _ = options(legacy, agents(log=log))
    report = run_specs(opts)
    assert statuses(report) == dict.fromkeys(
        ["a.py", "base.py", "c.py", "d.py", "e.py"], "accepted"
    )
    assert report.awaiting_approval is not None
    assert sorted(report.awaiting_approval["accepted"]) == sorted(report.modules)
    order = [m for role, m in log if role == "analyst"]
    assert order.index("base.py") < order.index("a.py")
    assert max(order.index("c.py"), order.index("d.py")) < order.index("e.py")
    with open_store(legacy / "state.db", backup=False) as store:
        specs = store.specs.for_project(1)
        assert sorted(s.module_path for s in specs) == sorted(report.modules)
        assert {s.status for s in specs} == {"accepted"}
        # the workflow set the run and the hash, and each review is another run
        for s in specs:
            assert s.body["run_id"] == s.run_id
            assert [r.run_id != s.run_id for r in store.specs.reviews(s.id)] == [True]


def test_never_more_than_workers_agents_at_once(tmp_path: Path) -> None:
    files = {f"m{i}.py": f"def f{i}():\n    return {i}\n" for i in range(6)}
    legacy = make_project(tmp_path, files)
    opts, fake = options(legacy, agents(), workers=2, delay_s=0.15)
    run_specs(opts)
    assert fake.max_active == 2
    assert len(fake.requests) == 12  # an Analyst and a Reviewer per module


def test_a_call_cycle_is_one_unit(tmp_path: Path) -> None:
    legacy = make_project(tmp_path)
    log: list[tuple[str, str]] = []
    seen: dict[str, Any] = {}

    def analyst(module: str, request: RunRequest) -> None:
        seen[module] = payload(request)

    opts, _ = options(legacy, agents(analyst=analyst, log=log))
    run_specs(opts)
    assert seen["c.py"]["context"]["call_cycle"] == ["d.py"]
    assert seen["d.py"]["context"]["call_cycle"] == ["c.py"]
    # both files of the cycle are in each other's context, so either may cite them
    assert {f["path"] for f in seen["c.py"]["files"]} == {"c.py", "d.py"}
    # e waits for the whole unit: both reviews come before e's Analyst
    last_review = max(
        i for i, (r, m) in enumerate(log) if r == "reviewer" and m in ("c.py", "d.py")
    )
    assert last_review < log.index(("analyst", "e.py"))


def test_one_bad_module_does_not_stop_the_others(tmp_path: Path) -> None:
    files = {
        "x.py": "def x():\n    return 1\n",
        "y.py": "import x\n\n\ndef y():\n    return x.x()\n",
        "z.py": "def z():\n    return 3\n",
    }
    legacy = make_project(tmp_path, files)
    log: list[tuple[str, str]] = []

    def analyst(module: str, request: RunRequest) -> Any:
        return {"purpose": ""} if module == "x.py" else None

    opts, _ = options(legacy, agents(analyst=analyst, log=log))
    report = run_specs(opts)
    assert statuses(report) == {
        "x.py": "needs_human",
        "y.py": "waiting",
        "z.py": "accepted",
    }
    assert log.count(("analyst", "x.py")) == 3  # three invalid outputs
    assert ("analyst", "y.py") not in log
    assert report.modules["x.py"]["reason"] == "3 invalid outputs"
    assert report.modules["y.py"]["reason"] == "waits for x.py"


def test_two_rejected_reviews_need_a_human(tmp_path: Path) -> None:
    legacy = make_project(tmp_path, {"r.py": "def r():\n    return 1\n"})
    log: list[tuple[str, str]] = []
    finding = {
        "verdict": "reject",
        "findings": [{"field": "purpose", "problem": "vague"}],
    }
    opts, _ = options(legacy, agents(reviewer=lambda m, r: finding, log=log))
    report = run_specs(opts)
    assert statuses(report) == {"r.py": "needs_human"}
    assert report.modules["r.py"]["reason"] == "2 rejected reviews"
    assert log == [("analyst", "r.py"), ("reviewer", "r.py")] * 2
    with open_store(legacy / "state.db", backup=False) as store:
        kept = store.specs.for_module(1, "r.py")
        # both rejected attempts and their reviews are kept
        assert [(s.attempt, s.status) for s in kept] == [
            (1, "rejected"),
            (2, "rejected"),
        ]
        assert all(len(store.specs.reviews(s.id)) == 1 for s in kept)


def test_the_second_attempt_gets_the_reviewers_findings(tmp_path: Path) -> None:
    legacy = make_project(tmp_path, {"r.py": "def r():\n    return 1\n"})
    feedback: list[Any] = []
    verdicts = iter(
        [{"verdict": "reject", "findings": [{"field": "purpose", "problem": "vague"}]}]
    )

    def analyst(module: str, request: RunRequest) -> None:
        feedback.append(payload(request)["context"].get("feedback"))

    opts, _ = options(
        legacy, agents(analyst=analyst, reviewer=lambda m, r: next(verdicts, None))
    )
    assert statuses(run_specs(opts)) == {"r.py": "accepted"}
    assert feedback == [None, ["purpose: vague"]]


def test_a_source_file_edited_during_a_run_is_caught(tmp_path: Path) -> None:
    legacy = make_project(tmp_path, {"s.py": "def s():\n    return 1\n"})
    source = tmp_path / "src" / "s.py"
    hashes: list[str] = []

    def analyst(module: str, request: RunRequest) -> None:
        hashes.append(payload(request)["files"][0]["sha256"])
        if len(hashes) == 1:  # someone edits the file while the agent works
            source.write_text("def s():\n    return 2\n", encoding="utf-8")

    opts, _ = options(legacy, agents(analyst=analyst))
    assert statuses(run_specs(opts)) == {"s.py": "accepted"}
    assert hashes[0] != hashes[1]  # the second attempt got a new context
    with open_store(legacy / "state.db", backup=False) as store:
        [spec] = store.specs.for_module(1, "s.py")
        assert spec.source_sha256 == hashes[1]
        failed = store.runs.for_project(1, agent="analyst", status="failed")
        assert len(failed) == 1 and "changed while the agent worked" in (
            failed[0].error or ""
        )


def test_approval_resumes_the_paused_run(tmp_path: Path) -> None:
    legacy = make_project(tmp_path, {"p.py": "def p():\n    return 1\n"})
    opts, _ = options(legacy, agents())
    assert run_specs(opts).awaiting_approval is not None
    report = approve_specs(opts, approve=True, author="gokul", reason="looks right")
    assert report.awaiting_approval is None
    assert report.approval == {
        "approve": True,
        "author": "gokul",
        "reason": "looks right",
        "decided": ["p.py"],
        "stale": [],
        "write_errors": [],
    }
    with open_store(legacy / "state.db", backup=False) as store:
        assert [s.status for s in store.specs.for_project(1)] == ["approved"]
        [decision] = store.decisions.for_project(1)
        assert decision.author == "gokul" and "p.py" in decision.body


def test_tracing_is_off_and_nothing_goes_over_the_network(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    legacy = make_project(tmp_path, {"n.py": "def n():\n    return 1\n"})
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "true")
    monkeypatch.setenv("LANGSMITH_API_KEY", "not-a-key")
    monkeypatch.delenv("LEGACY_ALCHEMY_TRACING", raising=False)
    attempts: list[Any] = []

    def refuse(*args: Any, **kwargs: Any) -> Any:
        attempts.append(args)
        raise OSError("network is off in this test")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    opts, _ = options(legacy, agents())
    assert statuses(run_specs(opts)) == {"n.py": "accepted"}
    assert attempts == []
    import os

    assert os.environ["LANGSMITH_TRACING"] == "false"
    assert os.environ["LANGCHAIN_TRACING_V2"] == "false"


def test_langgraph_is_imported_only_when_a_workflow_runs() -> None:
    code = (
        "import sys\n"
        "import legacy_alchemy.workflow.specs, legacy_alchemy.cli\n"
        "print('langgraph' in sys.modules)\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert out.stdout.strip() == "False"
