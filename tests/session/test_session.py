"""The session engine, driven only through `submit` (docs/kiro, prompt 04)."""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import relate

from legacy_alchemy.session.commands import COMMANDS
from legacy_alchemy.session.engine import Session
from legacy_alchemy.session.events import (
    Busy,
    ConfirmNeeded,
    Idle,
    Problem,
    Table,
    Text,
)
from legacy_alchemy.store import open_store
from legacy_alchemy.workflow.events import AgentStarted, GateReached, ModuleDone
from legacy_alchemy.workflow.runners import FakeRunner, RunRequest
from legacy_alchemy.workflow.stages.specs import Options
from tests.workflow.helpers import FILES, agents, make_project

SMALL = {"base.tl": "def b\n", "x/a.tl": "def a\ncall b\n", "y/c.tl": "def c\n"}
SAME_NAME = {"a.tl": "def save\n", "b.tl": "def save\n", "c.tl": "def d\n"}


class Driver:
    """A session whose events are collected, with fake agents."""

    def __init__(self, project: Path, respond: Any = None, **over: Any) -> None:
        self.events: list[Any] = []
        self.runners: list[FakeRunner] = []

        def new_options() -> Options:
            self.runners.append(FakeRunner(respond or agents()))
            given = Options(project / ".legacy-alchemy", self.runners[-1])
            return replace(given, **over)

        self.session = Session(project, new_options, self.events.append, author="me")

    def __call__(self, line: str) -> list[Any]:
        """Submit one line and return the events until the session is idle."""
        start = len(self.events)
        self.session.submit(line)
        assert self.session.wait(60)
        return self.events[start:]

    @property
    def calls(self) -> int:
        return sum(len(r.requests) for r in self.runners)


Open = Callable[..., Driver]


@pytest.fixture
def open_session(tmp_path: Path) -> Iterator[Open]:
    opened: list[Driver] = []

    def start(files: Any = SMALL, respond: Any = None, **over: Any) -> Driver:
        if not (tmp_path / "src").exists():
            make_project(tmp_path, files)
        opened.append(Driver(tmp_path, respond, **over))
        return opened[-1]

    yield start
    for driver in opened:
        driver.session.close()


def _of(events: list[Any], kind: type) -> list[Any]:
    return [e for e in events if isinstance(e, kind)]


def _words(events: list[Any]) -> str:
    """Everything the events say, as one text."""
    out = []
    for e in events:
        if isinstance(e, Text):
            out.append(e.markdown)
        elif isinstance(e, Problem):
            out.append(e.message)
        elif isinstance(e, ConfirmNeeded):
            out.append(e.question)
        elif isinstance(e, Table):
            out += [e.title, *(cell for row in e.rows for cell in row)]
    return "\n".join(out)


def test_help_names_every_command_and_what_costs_money(open_session: Open) -> None:
    [table] = _of(open_session()("/help"), Table)
    rows = {row[0].split()[0]: " ".join(row) for row in table.rows}
    assert set(rows) == {f"/{name}" for name in COMMANDS}
    assert {n for n, c in COMMANDS.items() if c.costs} == {"specs", "continue"}


def test_from_index_to_approved_spec(open_session: Open) -> None:
    s = open_session()
    assert "3 files" in _words(s("/index src"))
    asked = s("/specs")
    [question] = _of(asked, ConfirmNeeded)
    assert (question.modules, question.max_calls) == (3, 24)
    assert s.calls == 0

    done = s("yes")
    assert s.calls == 6
    assert len(_of(done, ModuleDone)) == 3
    assert isinstance(done[0], Busy) and isinstance(done[-1], Idle)
    assert _of(done, GateReached)

    shown = s("/approve")
    assert "x/a.tl" in _words(shown) and _of(shown, ConfirmNeeded)
    s("yes")
    assert "First line" in _words(s("/spec x/a.tl"))
    assert "BR-" in _words(s("/rules first line"))
    [table] = _of(s("/status"), Table)
    assert {row[2] for row in table.rows} == {"accepted"}


def test_nothing_starts_without_a_yes(open_session: Open) -> None:
    s = open_session()
    s("/specs")
    s("no")
    s("yes")  # no longer an answer to anything
    assert s.calls == 0


def test_another_command_withdraws_the_question(open_session: Open) -> None:
    s = open_session()
    s("/specs")
    s("/status")
    s("yes")
    assert s.calls == 0


def test_the_session_asks_about_cost_only_once(open_session: Open) -> None:
    s = open_session()
    s("/specs x")
    s("yes")
    s("/approve")
    s("yes")
    assert not _of(s("/specs y"), ConfirmNeeded)
    assert s.calls == 6


def test_specs_of_a_path_take_their_dependencies_along(open_session: Open) -> None:
    s = open_session()
    words = _words(s("/specs src/x"))  # typed from the project folder
    assert "base.tl" in words and "1 more" in words
    done = s("yes")
    assert {e.module for e in _of(done, ModuleDone)} == {"base.tl", "x/a.tl"}


def test_specs_of_an_unknown_path(open_session: Open) -> None:
    s = open_session()
    assert "nowhere" in _words(_of(s("/specs nowhere"), Problem))
    assert s.calls == 0


def test_stop_and_continue(open_session: Open) -> None:
    working = threading.Barrier(3, timeout=20)
    hold = threading.Event()

    def analyst(_module: str, _request: RunRequest) -> None:
        if not hold.is_set():
            working.wait()
            assert hold.wait(20)

    s = open_session(respond=agents(analyst=analyst))
    s("/specs")
    s.session.submit("yes")
    working.wait()  # two agents work
    s.session.submit("/specs")  # one run at a time
    s.session.submit("/status")  # reading goes on
    said = _words(s.events)
    assert "still working" in said and "base.tl" in said
    s.session.submit("/stop")
    hold.set()
    assert s.session.wait(30)
    before = s.calls
    assert before < 6

    done = s("/continue")
    assert _of(done, GateReached)
    assert s.calls == 6  # nothing is paid for twice


def test_continue_with_nothing_to_continue(open_session: Open) -> None:
    s = open_session()
    assert _of(s("/continue"), Problem) and s.calls == 0


def test_a_reached_limit_goes_on_with_a_higher_one(open_session: Open) -> None:
    s = open_session(max_calls=2)
    [question] = _of(s("/specs"), ConfirmNeeded)
    assert question.max_calls == 2
    s("yes")
    assert s.calls == 2
    assert "2" in _words(s("/continue")) and s.calls == 2
    s("/continue 20")
    assert s.calls == 6


def test_approval_covers_only_what_was_shown(open_session: Open) -> None:
    s = open_session()
    s("/specs")
    s("yes")
    s("/approve")
    source = s.session.project / "src" / "y" / "c.tl"
    source.write_text("def c\n# changed\n", encoding="utf-8", newline="\n")
    again = s("yes")
    assert _of(again, ConfirmNeeded) and "changed" in _words(again)
    with open_store(s.session.legacy_dir / "state.db", backup=False) as store:
        statuses = {store.specs.for_module(1, m)[-1].status for m in SMALL}
    assert statuses == {"accepted"}  # not one is approved yet
    s("yes")
    with open_store(s.session.legacy_dir / "state.db", backup=False) as store:
        assert store.specs.for_module(1, "base.tl")[-1].status == "approved"
        assert store.specs.for_module(1, "y/c.tl")[-1].status == "stale"


def test_reject_needs_a_reason_and_hands_it_to_the_agents(open_session: Open) -> None:
    prompts: list[str] = []

    def analyst(_module: str, request: RunRequest) -> None:
        prompts.append(request.prompt)

    s = open_session(respond=agents(analyst=analyst))
    s("/specs y")
    s("yes")
    assert "reason" in _words(_of(s("/reject"), Problem))
    s("/reject name the currency")
    s("yes")
    s("/specs y")
    assert "name the currency" in prompts[-1]


def test_gaps(open_session: Open) -> None:
    files = {
        "a.tl": "def one\n# 1\ndef two\ncall three\ndef three\n",
        "b.tl": "def b\n",
    }
    s = open_session(files)
    assert "no spec yet" in _words(s("/gaps"))
    s("/specs")
    s("yes")
    [table] = _of(s("/gaps"), Table)
    assert "2 of 4 parts" in table.title
    assert [row[:2] for row in table.rows] == [("a.tl", "2 of 3")]
    words = _words(s("/gaps a.tl"))
    assert "\ntwo\n3-4\ncalls three\n" in words, "the module is in the title"
    assert "Every part" in _words(s("/gaps b.tl"))
    assert _of(s("/gaps nowhere"), Problem)
    assert "2 of 3 parts not cited" in _words(s("/approve"))


def test_gaps_never_says_all_is_well_about_a_file_it_could_not_read(
    open_session: Open,
) -> None:
    s = open_session({"a.tl": "def a\n", "odd.tl": "# no unit\n"})
    s("/specs")
    s("yes")
    words = _words(s("/gaps"))
    assert "Every part of 1 module" in words
    assert "1 file with nothing it could recognise" in words
    assert "no program units" in _words(s("/gaps odd.tl"))


def test_gaps_without_any_code_says_so(open_session: Open) -> None:
    assert "/index" in _words(open_session({})("/gaps"))


def test_nothing_to_approve(open_session: Open) -> None:
    assert "Nothing waits" in _words(_of(open_session()("/approve"), Problem))


def test_callers_and_callees(open_session: Open) -> None:
    s = open_session()
    assert "x/a.tl" in _words(s("/callers b"))
    assert "base.b" in _words(s("/callees a"))


def test_a_name_with_several_units_is_never_guessed(open_session: Open) -> None:
    s = open_session(SAME_NAME)
    for command in ("/callers", "/callees", "/impact"):
        words = _words(s(f"{command} save"))
        assert "a.tl" in words and "b.tl" in words and "2 units" in words
    assert "2 units" not in _words(s("/impact a.tl:save"))


def test_impact_separates_certain_from_likely(open_session: Open) -> None:
    s = open_session(FILES)
    assert "Certain" in _words(s("/impact b"))
    graph = relate.connect(str(s.session.legacy_dir / "code.rl"))
    try:
        graph.execute(
            "MATCH (:Entity)-[r:CALLS]->(:Entity) "
            "SET r.resolution = 'heuristic'"
        )
        graph.commit()
    finally:
        graph.close()
    words = _words(s("/impact b"))
    assert "Likely" in words and "Certain" not in words and "a.tl" in words
    assert "likely" in _words(s("/callers b"))


def test_specs_written_elsewhere_only_need_approval(open_session: Open) -> None:
    """The MCP tools leave accepted specs without a run."""
    s = open_session()
    s("/specs")
    s("yes")
    (s.session.legacy_dir / "workflow.db").unlink()
    again = s("/specs")
    assert _of(again, GateReached) and not _of(again, ConfirmNeeded)
    assert s.calls == 6
    s("/approve")
    s("yes")
    assert "approved and current" in _words(s("/specs"))


def test_the_question_counts_only_what_is_left(open_session: Open) -> None:
    first = open_session(max_calls=2)
    first("/specs")
    first("yes")
    second = open_session()
    [question] = _of(second("/continue 5"), ConfirmNeeded)
    assert question.max_calls == 3  # two of the five are spent


def test_an_unknown_command_suggests_the_nearest(open_session: Open) -> None:
    s = open_session()
    assert "/status" in _words(_of(s("/statsu"), Problem))
    assert "/callers" in _words(_of(s("/callers"), Problem))  # how to use it


def test_an_unexpected_error_does_not_end_the_session(
    open_session: Open, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: Any) -> None:
        raise ValueError("oops")

    s = open_session()
    for name in ("status", "index"):  # one quick, one in the background
        monkeypatch.setitem(COMMANDS, name, replace(COMMANDS[name], run=broken))
        assert "oops" in _words(_of(s(f"/{name}"), Problem))
    assert _of(s("/help"), Table)


def test_a_project_without_an_index_says_what_to_do(tmp_path: Path) -> None:
    (tmp_path / ".legacy-alchemy").mkdir()
    s = Driver(tmp_path)
    for line in ("/status", "/callers x", "/specs"):
        assert "/index" in _words(_of(s(line), Problem))


def test_another_process_at_work_leaves_reading_possible(open_session: Open) -> None:
    from tests.workflow.test_review_fixes import hold_lock

    s = open_session()
    holder = hold_lock(s.session.legacy_dir)
    try:
        s("/specs")
        assert "another" in _words(_of(s("yes"), Problem))
        assert _of(s("/status"), Table)
    finally:
        holder.kill()
        holder.wait()


def test_closing_stops_the_agents(open_session: Open) -> None:
    started = threading.Event()

    class UntilStopped(FakeRunner):
        def run(self, request: RunRequest) -> Any:
            started.set()
            assert self.stopped.wait(20)
            return super().run(request)

    s = open_session()
    runner = UntilStopped(agents())
    s.session.new_options = lambda: Options(s.session.legacy_dir, runner)
    s("/specs")
    s.session.submit("yes")
    assert started.wait(20)
    s.session.close()
    assert runner.stopped.is_set()
    assert _of(s.events, AgentStarted)


def test_a_question_is_not_answered_yet(open_session: Open) -> None:
    s = open_session()
    assert "next version" in _words(s("what does this do?"))
    assert s("") == []
