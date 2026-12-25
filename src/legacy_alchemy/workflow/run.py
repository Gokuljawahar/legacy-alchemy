"""Running a workflow: threads, checkpoints, resume, stop and report.

What the agents do, and in which order, is in `stages/`.
"""

from __future__ import annotations

import os
import sys
import threading
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from typing import Any

from legacy_alchemy.store.checkpoints import (
    CHECKPOINT_DB,
    THREAD_PREFIX,
    CallBudget,
    TransientStoreError,
    checkpoint_connection,
)
from legacy_alchemy.workflow.events import (
    Event,
    GateReached,
    LimitReached,
    RunStopped,
    tell,
)
from legacy_alchemy.workflow.lock import project_lock
from legacy_alchemy.workflow.runners import Runner, RunnerStopped
from legacy_alchemy.workflow.stages.specs import (
    ActInput,
    Options,
    SpecRunState,
    _act,
    _approve,
    _dispatch,
    _pause,
    _plan,
    _route,
    run_started,
)

#: every variable langsmith reads to decide whether to trace
TRACING_VARIABLES = (
    "LANGSMITH_TRACING_V2",
    "LANGCHAIN_TRACING_V2",
    "LANGSMITH_TRACING",
    "LANGCHAIN_TRACING",
)


class NothingToApprove(RuntimeError):
    """No run is waiting for approval."""


def tracing_off() -> None:
    """Hosted tracing stays off unless the user opts in (R1.3): every
    variable langsmith reads is set to false, and langsmith's cache of them
    is cleared if it was loaded."""
    if os.environ.get("LEGACY_ALCHEMY_TRACING") == "1":
        return
    for name in TRACING_VARIABLES:
        os.environ[name] = "false"
    utils = sys.modules.get("langsmith.utils")
    cached = getattr(utils, "get_env_var", None)
    if cached is not None and hasattr(cached, "cache_clear"):
        cached.cache_clear()


@contextmanager
def _no_tracing() -> Iterator[None]:
    tracing_off()
    if os.environ.get("LEGACY_ALCHEMY_TRACING") == "1":
        yield
        return
    from langsmith.run_helpers import tracing_context

    with tracing_context(enabled=False):
        yield


def _compile(
    options: Options, saver: Any, budget: CallBudget, stop: threading.Event
) -> Any:
    from langgraph.graph import END, START, StateGraph
    from langgraph.types import RetryPolicy

    # LangGraph's add_node overloads do not type closures like these; Any here only.
    g: Any = StateGraph(SpecRunState)
    g.add_node("plan", _plan(options))
    g.add_node("dispatch", _dispatch(options, budget, stop))
    g.add_node(
        "act",
        _act(options, budget, stop),
        input_schema=ActInput,
        retry_policy=RetryPolicy(max_attempts=3, retry_on=TransientStoreError),
    )
    g.add_node("pause", _pause)
    g.add_node("approve", _approve(options))
    g.add_edge(START, "plan")
    g.add_edge("plan", "dispatch")
    g.add_conditional_edges("dispatch", _route, ["act", "pause", "approve"])
    g.add_edge("act", "dispatch")
    g.add_edge("pause", "dispatch")
    g.add_edge("approve", END)
    return g.compile(checkpointer=saver)


@dataclass(frozen=True)
class RunReport:
    """Where the run stopped."""

    modules: dict[str, dict[str, Any]]
    #: the summary shown at the approval pause, when the run waits there
    awaiting_approval: dict[str, Any] | None
    approval: dict[str, Any] | None
    #: agent calls this run has started, killed ones included
    calls: int = 0
    #: the run stopped at its call limit; only a higher --max-calls continues
    limit_reached: bool = False
    thread: str = ""
    #: the limit saved with the run (None: none)
    max_calls: int | None = None
    extra: dict[str, Any] = field(default_factory=dict)
    #: the caller stopped it; the next run goes on
    stopped: bool = False

    @property
    def reasons(self) -> dict[str, str]:
        return {m: p["reason"] for m, p in self.modules.items()}


def _config(thread: str, options: Options) -> dict[str, Any]:
    return {
        "configurable": {"thread_id": thread},
        "max_concurrency": max(1, options.workers),
        "recursion_limit": 10_000,
    }


def _pending(snapshot: Any) -> list[dict[str, Any]]:
    return [
        i.value
        for t in snapshot.tasks
        for i in getattr(t, "interrupts", ())
        if isinstance(i.value, dict)
    ]


def _threads(graph: Any, options: Options) -> tuple[str, Any, str | None]:
    """(the current thread, its snapshot, the thread before it). The current
    thread is the first one that is not finished."""
    n = 1
    previous: str | None = None
    while True:
        thread = f"{THREAD_PREFIX}{n}"
        snapshot = graph.get_state(_config(thread, options))
        if not snapshot.values or snapshot.next:
            return thread, snapshot, previous
        previous, n = thread, n + 1


def _report(graph: Any, thread: str, options: Options, budget: CallBudget) -> RunReport:
    snapshot = graph.get_state(_config(thread, options))
    pending = _pending(snapshot)
    values = snapshot.values
    approval_wait = next((p for p in pending if p.get("kind") == "approval"), None)
    limit = any(p.get("kind") == "limit" for p in pending)
    spent = budget.get(thread)
    return RunReport(
        dict(values.get("modules", {})),
        approval_wait,
        values.get("approval"),
        calls=spent.calls,
        limit_reached=limit,
        thread=thread,
        max_calls=spent.max_calls,
    )


@contextmanager
def _graph(
    options: Options, budget: CallBudget, stop: threading.Event
) -> Iterator[Any]:
    from langgraph.checkpoint.sqlite import SqliteSaver

    conn = checkpoint_connection(options.legacy_dir / CHECKPOINT_DB)
    try:
        yield _compile(options, SqliteSaver(conn), budget, stop)
    finally:
        conn.close()


def _carry_from(
    graph: Any, previous: str | None, options: Options
) -> dict[str, list[str]]:
    """Feedback for a new plan: the reason specs were rejected at approval."""
    if previous is None:
        return {}
    values = graph.get_state(_config(previous, options)).values
    approval = values.get("approval") or {}
    if approval.get("approve", True):
        return {}
    author, reason = approval.get("author", ""), approval.get("reason", "")
    why = f"Rejected at approval by {author}: {reason}"
    return {m: [why] for m in approval.get("decided", [])}


def _invoke(
    graph: Any,
    payload: Any,
    config: Mapping[str, Any],
    runner: Runner,
    stop: threading.Event,
) -> None:
    """`graph.invoke` in a worker thread, so that Ctrl+C reaches this one at
    once (a blocked wait may not see it, on Windows above all). Ctrl+C sets
    *stop*, which the caller may also set from another thread. Then the agents
    are stopped, which Ctrl+C does not reach in their own process group, and no
    new call starts. The stopped calls stay `started` in the checkpoint; the
    next `run` makes them again."""
    failure: list[BaseException] = []

    def work() -> None:
        try:
            graph.invoke(payload, config)
        except BaseException as exc:  # handed to the caller below
            failure.append(exc)

    worker = threading.Thread(target=work, name="legacy-alchemy-run", daemon=True)
    worker.start()
    try:  # around the whole loop: Ctrl+C may arrive between two waits
        while worker.is_alive():
            worker.join(0.2)
            if stop.is_set():
                runner.stop()
    except KeyboardInterrupt:
        stop.set()
        runner.stop()
        while worker.is_alive():
            worker.join(0.2)
        raise
    if failure and not (stop.is_set() and isinstance(failure[0], RunnerStopped)):
        raise failure[0]


def _ended(options: Options, report: RunReport) -> RunReport:
    """Tell the watcher how the run ended."""
    event: Event | None = None
    if report.stopped:
        event = RunStopped(thread=report.thread)
    elif report.limit_reached:
        event = LimitReached(
            thread=report.thread, calls=report.calls, max_calls=report.max_calls
        )
    elif gate := report.awaiting_approval:
        event = GateReached(
            thread=report.thread,
            accepted=tuple(gate["accepted"]),
            needs_human=tuple(gate["needs_human"]),
            waiting=tuple(gate["waiting"]),
        )
    if event is not None:
        tell(options.on_event, event)
    return report


def current_run(options: Options) -> RunReport | None:
    """The run that is not finished, or None. Takes no lock and starts nothing,
    so it can be asked while another process works."""
    if not (options.legacy_dir / CHECKPOINT_DB).exists():
        return None
    budget = CallBudget(options.legacy_dir / CHECKPOINT_DB)
    with _no_tracing(), _graph(options, budget, threading.Event()) as graph:
        thread, snapshot, _previous = _threads(graph, options)
        if not snapshot.values:
            return None
        return _report(graph, thread, options, budget)


def run_specs(options: Options, stop: threading.Event | None = None) -> RunReport:
    """Run the spec workflow of the project in `options.legacy_dir`: resume
    the current run, or start a new one with a new plan. Stops at the
    approval pause, or at the run's call limit. One process at a time
    (RunLocked).

    The limit is saved with the run: `options.max_calls` replaces it, None
    keeps it. A run at its limit makes no call until the limit is raised.

    Setting *stop* from another thread does what Ctrl+C does, and the report
    says `stopped`."""
    from langgraph.types import Command

    stop = stop or threading.Event()
    budget = CallBudget(options.legacy_dir / CHECKPOINT_DB)
    with (
        project_lock(options.legacy_dir),
        _no_tracing(),
        _graph(options, budget, stop) as graph,
    ):
        thread, snapshot, previous = _threads(graph, options)
        config = _config(thread, options)
        pending = _pending(snapshot)
        if any(p.get("kind") == "approval" for p in pending):
            # waits for `approve`
            return _ended(options, _report(graph, thread, options, budget))
        if not snapshot.values:
            budget.start(thread, options.max_calls)
        elif options.max_calls is not None:
            budget.set_limit(thread, options.max_calls)
        if any(p.get("kind") == "limit" for p in pending):
            if budget.get(thread).reached:
                return _ended(options, _report(graph, thread, options, budget))
            payload: Any = Command(resume={"continue": True})
        elif snapshot.values:
            payload = None  # resume after a crash or Ctrl+C
        else:
            payload = {"carry": _carry_from(graph, previous, options)}
        if snapshot.values.get("units"):  # a new run says so after planning
            values = snapshot.values
            tell(
                options.on_event,
                run_started(thread, values["modules"], values["waves"]),
            )
        try:
            _invoke(graph, payload, config, options.runner, stop)
        except KeyboardInterrupt:
            tell(options.on_event, RunStopped(thread=thread))
            raise
        report = _report(graph, thread, options, budget)
        finished = report.limit_reached or report.awaiting_approval is not None
        stopped = stop.is_set() and not finished
        return _ended(options, replace(report, stopped=stopped))


def approve_specs(
    options: Options, *, approve: bool, author: str, reason: str
) -> RunReport:
    """Answer the approval pause. Starts no agent: when no run waits for
    approval it raises NothingToApprove."""
    from langgraph.types import Command

    budget = CallBudget(options.legacy_dir / CHECKPOINT_DB)
    with (
        project_lock(options.legacy_dir),
        _no_tracing(),
        _graph(options, budget, threading.Event()) as graph,
    ):
        thread, snapshot, _previous = _threads(graph, options)
        if not any(p.get("kind") == "approval" for p in _pending(snapshot)):
            raise NothingToApprove("no run is waiting for approval")
        graph.invoke(
            Command(resume={"approve": approve, "author": author, "reason": reason}),
            _config(thread, options),
        )
        return _report(graph, thread, options, budget)
