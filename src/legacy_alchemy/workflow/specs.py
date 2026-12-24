"""The spec workflow on LangGraph (platform-v1 task 17, R6.1 to R6.6).

    plan -> dispatch -> act (one per module, up to --workers at once) -> dispatch
                     -> pause (interrupt) when --max-calls is reached
                     -> approve (interrupt) when nothing is left to send

Each `legacy-alchemy run` that does not resume an unfinished one is a new
LangGraph thread (`specs-1`, `specs-2`, ...) and starts with a new plan.

- **plan** indexes the source again, so changed and new files count, then
  reads the modules, the file dependency graph, its call cycles (each one
  unit) and the waves, dependencies first. A module whose accepted or
  approved spec still hashes as written keeps it without an agent call; a
  changed one is marked stale and redone; one rejected at approval is redone
  with the reason as feedback; one that needed a human is tried again.
- **dispatch** starts an `agent_runs` row for each module that is ready in the
  current wave, so the run id exists, and is in the checkpoint, before the
  agent starts. A unit that depends on a module needing a human waits. It
  starts no more calls than the run's limit leaves, and a module whose file
  is gone needs a human.
- **act** counts the call (`CallBudget`, committed before the agent starts,
  so a killed call counts), makes one agent call (Analyst or Reviewer) for
  one module, validates it against its contract, and saves the result. It is
  idempotent: a run that already finished is read back, never repeated, so a
  crash between saving and checkpointing neither repeats the agent nor adds
  an attempt.
- **pause** stops the run cleanly at its call limit, which is saved with the
  run; only a `run` with a higher `--max-calls` continues it.
- **approve** waits with `interrupt` for `approve_specs`. A spec whose module,
  given files or cited files changed since it was written is marked stale,
  not approved.

Ctrl+C stops the running agents (`Runner.stop`; they are in their own process
group, so Ctrl+C does not reach them) and starts no new one. The stopped
calls are made again by the next `run`.

LangGraph provides the parallelism (`Send`, `max_concurrency`), the resume
(`SqliteSaver`), the retries of a busy database (`RetryPolicy`) and the pauses
(`interrupt`). Nothing here is a queue, a lease or a scheduler. One process
at a time works on a project (`project_lock`).

`langgraph` is imported only when a workflow runs. Hosted tracing is off
unless the user sets LEGACY_ALCHEMY_TRACING=1 (R1.3).
"""

from __future__ import annotations

import json
import os
import sys
import threading
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any, Literal, TypedDict

from legacy_alchemy.contracts.specs import (
    ANALYST_INPUT,
    ANALYST_OUTPUT,
    REVIEWER_INPUT,
    REVIEWER_OUTPUT,
    AnalystContent,
    AnalystInput,
    AnalystOutput,
    ContextFile,
    ContractError,
    ReviewContent,
    ReviewerInput,
    cited_files,
    validate_review,
    validate_spec,
)
from legacy_alchemy.services import specs as spec_views
from legacy_alchemy.services.indexing import index_project
from legacy_alchemy.services.query import STATE_DB, QueryService, load_query
from legacy_alchemy.store import Store, open_store
from legacy_alchemy.store.checkpoints import (
    CHECKPOINT_DB,
    THREAD_PREFIX,
    CallBudget,
    TransientStoreError,
    checkpoint_connection,
)
from legacy_alchemy.store.models import CitationInput, RuleInput, SpecRow
from legacy_alchemy.workflow import context as ctx
from legacy_alchemy.workflow.lock import project_lock
from legacy_alchemy.workflow.runners import (
    Runner,
    RunnerError,
    RunnerStopped,
    RunRequest,
    Usage,
)

#: three invalid outputs, two rejected reviews, or three changes of the source
#: while an agent worked, and a module needs a human (R6.6)
MAX_INVALID = 3
MAX_REJECTED = 2
MAX_STALE = 3
#: The most agent calls one module can take before it is accepted or needs a
#: human: 2 source changes + 2 invalid outputs + 1 rejected review are not
#: final, a rejection needs a second Analyst attempt (2 saved specs), and the
#: last call is final. 2 + 2 + 1 + 2 + 1 = 8.
MAX_CALLS_PER_MODULE = (
    (MAX_STALE - 1) + (MAX_INVALID - 1) + (MAX_REJECTED - 1) + MAX_REJECTED + 1
)
PROMPTS = Path(__file__).resolve().parents[1] / "resources" / "agents"
#: the agent of runs a coding agent makes through la_spec_context / la_spec_write
HOST_AGENT = "host-analyst"

Status = Literal["todo", "review", "accepted", "needs_human", "waiting"]
FINISHED = frozenset({"accepted", "needs_human", "waiting"})
#: every variable langsmith reads to decide whether to trace
TRACING_VARIABLES = (
    "LANGSMITH_TRACING_V2",
    "LANGCHAIN_TRACING_V2",
    "LANGSMITH_TRACING",
    "LANGCHAIN_TRACING",
)


class NothingToApprove(RuntimeError):
    """No run is waiting for approval."""


def _merge(
    old: Mapping[str, dict[str, Any]], new: Mapping[str, dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    """Reducer: each module's progress is replaced by its newest version."""
    return {**old, **new}


class SpecRunState(TypedDict, total=False):
    #: given by `run_specs` when a thread starts: module -> feedback that
    #: carries over from the previous run (a rejection at approval)
    carry: dict[str, list[str]]
    units: list[list[str]]  # each unit: one module, or the files of a cycle
    depends: dict[str, list[int]]  # unit index -> the units it depends on
    waves: list[list[int]]  # unit indexes, dependencies first
    modules: Annotated[dict[str, dict[str, Any]], _merge]
    limited: bool  # dispatch held work back because of --max-calls
    approval: dict[str, Any]


class ActInput(TypedDict):
    module: str
    role: Literal["analyst", "reviewer"]
    run_id: int
    progress: dict[str, Any]


@dataclass(frozen=True)
class Options:
    legacy_dir: Path
    runner: Runner
    workers: int = 2
    timeout_s: float = 600.0
    max_budget_usd: float | None = None
    #: agent calls allowed in the whole run, counted across resumes
    max_calls: int | None = None
    #: tests only: called after a spec is saved and committed, before the
    #: checkpoint (to kill the process exactly there)
    after_save: Callable[[str, int], None] | None = None


def _new_progress(**over: Any) -> dict[str, Any]:
    p: dict[str, Any] = {
        "status": "todo",
        "invalid": 0,
        "rejected": 0,
        "stale": 0,
        "feedback": [],
        "run_id": None,
        "spec_id": None,
        "reason": "",
    }
    p.update(over)
    return p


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


# ---------------------------------------------------------------------------
# Plan
# ---------------------------------------------------------------------------


def _source_root(store: Store, legacy_dir: Path) -> Path:
    project = store.projects.get_by_root(str(legacy_dir.parent.resolve()))
    if project is None:
        raise RuntimeError("the project has not been analyzed yet")
    return Path(project.source_root or project.root_path)


def _cited(store: Store, spec_id: int) -> dict[str, str]:
    return {c.path: c.file_sha256 for c in store.specs.citations(spec_id)}


def _given(store: Store, spec: SpecRow) -> dict[str, str]:
    """Every file the Analyst was given for this spec: path -> hash then."""
    run = store.runs.get(spec.run_id)
    files = run.input.get("files", []) if run and isinstance(run.input, dict) else []
    return {str(f["path"]): str(f["sha256"]) for f in files}


def _is_current(store: Store, root: Path, spec: SpecRow) -> bool:
    """The module, every file the Analyst was given (a copybook no rule cites
    can still matter) and every cited file hash as they did."""
    files = {**_given(store, spec), **_cited(store, spec.id)}
    return ctx.spec_is_current(root, spec.module_path, spec.source_sha256, files)


def _carried(
    store: Store, root: Path, project_id: int, module: str, carry: list[str]
) -> dict[str, Any]:
    """A module's progress at the start of a new plan: an accepted or
    approved spec that is still current is kept without an agent call; a
    changed one is marked stale and redone; anything else (no spec, a
    rejected one, one that needed a human) is tried again, with *carry* as
    feedback."""
    specs = store.specs.for_module(project_id, module)
    latest = specs[-1] if specs else None
    if latest is None:
        return _new_progress()
    current = _is_current(store, root, latest)
    if latest.status in ("accepted", "approved") and current:
        return _new_progress(status="accepted", spec_id=latest.id)
    if latest.status == "draft" and current:  # written through la_spec_write
        return _new_progress(status="review", spec_id=latest.id)
    if latest.status != "rejected" and not current:
        store.specs.set_status(latest.id, "stale")
        return _new_progress(feedback=["the source changed since the last spec"])
    return _new_progress(feedback=list(carry))


def _plan(options: Options) -> Callable[[SpecRunState], SpecRunState]:
    def plan(state: SpecRunState) -> SpecRunState:
        if state.get("units"):
            return {}  # resumed: the plan is in the checkpoint
        import networkx as nx

        store = open_store(options.legacy_dir / STATE_DB, backup=False)
        try:
            root = _source_root(store, options.legacy_dir)
            index_project(store, root, project_root=options.legacy_dir.parent)
        finally:
            store.close()
        graph = load_query(options.legacy_dir)
        try:
            pid = graph.project_id
            mods = spec_views.modules(graph)
            fg = graph.file_graph().subgraph(mods).copy()
        finally:
            graph.close()
        fg.add_nodes_from(mods)
        blocks = nx.condensation(fg)  # a -> b: a depends on b; a cycle is a block
        members: dict[int, list[str]] = {}
        for path, block in blocks.graph["mapping"].items():
            members.setdefault(block, []).append(path)
        order = sorted(members, key=lambda b: sorted(members[b])[0])
        index = {b: i for i, b in enumerate(order)}
        units = [sorted(members[b]) for b in order]
        depends = {
            str(index[b]): sorted(index[d] for d in blocks.successors(b)) for b in order
        }
        waves = [
            sorted(index[b] for b in gen)
            for gen in nx.topological_generations(blocks.reverse(copy=True))
        ]
        carry = state.get("carry", {})
        store = open_store(options.legacy_dir / STATE_DB, backup=False)
        try:
            store.begin_write()
            modules = {m: _carried(store, root, pid, m, carry.get(m, [])) for m in mods}
            store.commit()
        finally:
            store.close()
        return {"units": units, "depends": depends, "waves": waves, "modules": modules}

    return plan


# ---------------------------------------------------------------------------
# Dispatch
# ---------------------------------------------------------------------------


def _blocked_by(state: SpecRunState, unit: int) -> str | None:
    """A module this unit depends on that will not be accepted, if any."""
    for dep in state["depends"].get(str(unit), []):
        for m in state["units"][dep]:
            if state["modules"][m]["status"] in ("needs_human", "waiting"):
                return m
    return None


def _start_run(
    store: Store, project_id: int, role: str, contract: str, data: dict[str, Any]
) -> int:
    """A started run for this module and role, reusing one a crash left
    behind before it reached the checkpoint."""
    for run in store.runs.for_project(project_id, agent=role, status="started"):
        if isinstance(run.input, dict) and run.input.get("module_path") == data.get(
            "module_path"
        ):
            if run.input.get("spec_run_id") == data.get("spec_run_id"):
                return run.id
    return store.runs.start(project_id, role, contract, data).id


def _current_wave(state: SpecRunState) -> list[int] | None:
    mods = state["modules"]
    for w in state["waves"]:
        if any(mods[m]["status"] not in FINISHED for u in w for m in state["units"][u]):
            return w
    return None


def _thread() -> str:
    """The LangGraph thread of the node that is running."""
    from langgraph.config import get_config

    return str(get_config()["configurable"]["thread_id"])


def _dispatch(
    options: Options, budget: CallBudget, stop: threading.Event
) -> Callable[..., SpecRunState]:
    def dispatch(state: SpecRunState) -> SpecRunState:
        if stop.is_set():
            raise RunnerStopped("stopped (Ctrl+C)")
        wave = _current_wave(state)
        if wave is None:
            return {"limited": False}
        mods = state["modules"]
        spent = budget.get(_thread())
        left = None if spent.max_calls is None else spent.max_calls - spent.calls
        limited = False
        updates: dict[str, dict[str, Any]] = {}
        graph = load_query(options.legacy_dir)
        store = open_store(options.legacy_dir / STATE_DB, backup=False)
        try:
            store.begin_write()
            pid = graph.project_id
            for unit in wave:
                blocker = _blocked_by(state, unit)
                for m in state["units"][unit]:
                    p = dict(mods[m])
                    if p["status"] in FINISHED or p["run_id"] is not None:
                        continue
                    if blocker is not None:
                        p.update(status="waiting", reason=f"waits for {blocker}")
                        updates[m] = p
                        continue
                    if left is not None and left <= 0:
                        limited = True
                        continue
                    try:
                        if p["status"] == "todo":
                            data = _analyst_data(graph, store, state, unit, m, p)
                            role, contract = "analyst", ANALYST_INPUT
                        else:  # review
                            data = _reviewer_data(store, p["spec_id"])
                            role, contract = "reviewer", REVIEWER_INPUT
                    except FileNotFoundError as exc:
                        p.update(status="needs_human", reason=f"missing: {exc}")
                        updates[m] = p
                        continue
                    p["run_id"] = _start_run(store, pid, role, contract, data)
                    if role == "reviewer":
                        store.specs.set_status(p["spec_id"], "in_review")
                    if left is not None:
                        left -= 1
                    updates[m] = p
            store.commit()
        finally:
            store.close()
            graph.close()
        return {"modules": updates, "limited": limited}

    return dispatch


def _analyst_data(
    graph: QueryService,
    store: Store,
    state: SpecRunState,
    unit: int,
    module: str,
    progress: Mapping[str, Any],
) -> dict[str, Any]:
    """The Analyst's input without its run id (the run row's own id)."""
    deps: dict[str, str] = {}
    for dep_unit in state["depends"].get(str(unit), []):
        for dep in state["units"][dep_unit]:
            spec_id = state["modules"][dep].get("spec_id")
            spec = store.specs.get(spec_id) if spec_id else None
            if spec is not None:
                deps[dep] = str(spec.body.get("purpose", ""))
    given = ctx.analyst_input(
        graph,
        1,  # placeholder; replaced by the run id
        module,
        unit=state["units"][unit],
        dependency_specs=deps,
        feedback=progress.get("feedback", []),
    )
    data = given.model_dump(mode="json")
    data.pop("run_id")
    return data


def start_host_run(graph: QueryService, store: Store, module: str) -> AnalystInput:
    """An Analyst input for the coding agent that calls `la_spec_context`,
    built as a run builds it: the module's call cycle is its unit, and the
    purposes of its dependencies' current specs come along. Its run is
    started for `la_spec_write` (agent HOST_AGENT, so a `run` never reuses
    it). In an open write transaction."""
    import networkx as nx

    mods = spec_views.modules(graph)
    if module not in mods:
        raise KeyError(f"not a module: {module}")
    fg = graph.file_graph().subgraph(mods).copy()
    fg.add_nodes_from(mods)
    unit = sorted(next(c for c in nx.strongly_connected_components(fg) if module in c))
    deps: dict[str, str] = {}
    for dep in sorted({d for m in unit for d in fg.successors(m)} - set(unit)):
        specs = store.specs.for_module(graph.project_id, dep)
        if specs:
            deps[dep] = str(specs[-1].body.get("purpose", ""))
    data = ctx.analyst_input(
        graph, 1, module, unit=unit, dependency_specs=deps
    ).model_dump(mode="json")
    data.pop("run_id")
    run = store.runs.start(graph.project_id, HOST_AGENT, ANALYST_INPUT, data)
    return AnalystInput.model_validate({**data, "run_id": run.id})


def _reviewer_data(store: Store, spec_id: int) -> dict[str, Any]:
    spec = store.specs.get(spec_id)
    assert spec is not None
    analyst = store.runs.get(spec.run_id)
    assert analyst is not None and isinstance(analyst.input, dict)
    return {
        "module_path": spec.module_path,
        "spec_run_id": spec.run_id,
        "spec_id": spec.id,
        "spec": spec.body,
        "files": analyst.input["files"],
        "sources": analyst.input.get("context", {}).get("sources", {}),
    }


# ---------------------------------------------------------------------------
# Act
# ---------------------------------------------------------------------------


def _prompt(name: str, payload: Mapping[str, Any], prefix: str = "") -> str:
    template = (PROMPTS / f"{name}.md").read_text(encoding="utf-8")
    body = json.dumps(payload, indent=1, ensure_ascii=False)
    return template.replace("{rule_id_prefix}", prefix).replace("{input}", body)


def _record_cost(
    store: Store, pid: int, run_id: int, role: str, module: str, usage: Usage
) -> None:
    """What the agent reported; a field it did not report stays NULL."""
    store.specs.add_cost(
        pid,
        run_id,
        "specs",
        role,
        module_path=module,
        model=usage.model,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cost_usd=usage.cost_usd,
    )


def _act(
    options: Options, budget: CallBudget, stop: threading.Event
) -> Callable[..., SpecRunState]:
    def act(job: ActInput) -> SpecRunState:
        store = open_store(options.legacy_dir / STATE_DB, backup=False)
        try:
            run = store.runs.get(job["run_id"])
            assert run is not None, job
            project = store.projects.get(run.project_id)
            assert project is not None
            root = Path(project.source_root or project.root_path)
            progress = dict(job["progress"], run_id=None)
            store.commit()  # no read transaction while the agent works
            if run.status == "started":
                if stop.is_set():
                    raise RunnerStopped("stopped (Ctrl+C)")
                # counted and committed before the agent starts, so a call
                # whose process is killed still counts
                if not budget.take(_thread()):
                    # --max-calls: the run stays started; dispatch reuses it
                    return {"modules": {job["module"]: progress}}
                store.begin_write()
                store.runs.agent_started(run.id)
                store.commit()
                outcome = (
                    _analyse(options, store, run, root, job["module"])
                    if job["role"] == "analyst"
                    else _review(options, store, run, root, job["module"])
                )
            else:  # finished before a crash: read it back, do not repeat it
                outcome = run.output or {"outcome": "invalid", "errors": [run.error]}
            return {"modules": {job["module"]: _advance(progress, outcome)}}
        finally:
            store.close()

    return act


def _finish(
    store: Store, run_id: int, status: Any, outcome: dict[str, Any], error: str = ""
) -> dict[str, Any]:
    store.runs.finish(run_id, status, output=outcome, error=error or None)
    store.commit()
    return outcome


def _call(
    options: Options,
    store: Store,
    run: Any,
    request: RunRequest,
    module: str,
    failed: dict[str, Any],
) -> Any:
    """The agent's content, or None after recording a failed call. Usage is
    recorded either way: what was reported, NULL otherwise."""
    try:
        result = options.runner.run(request)
    except RunnerError as exc:
        store.begin_write()
        _record_cost(store, run.project_id, run.id, request.role, module, exc.usage)
        _finish(store, run.id, "failed", {**failed, "errors": [str(exc)]}, str(exc))
        return None
    store.begin_write()  # everything from here on writes
    _record_cost(store, run.project_id, run.id, request.role, module, result.usage)
    return result


def _analyse(
    options: Options, store: Store, run: Any, root: Path, module: str
) -> dict[str, Any]:
    given = AnalystInput.model_validate({**run.input, "run_id": run.id})
    prefix = given.context.get("rule_id_prefix", "")
    request = RunRequest(
        run_id=run.id,
        role="analyst",
        prompt=_prompt("analyst", given.model_dump(mode="json"), prefix),
        output_schema=AnalystContent.model_json_schema(),
        workdir=root,
        timeout_s=options.timeout_s,
        max_budget_usd=options.max_budget_usd,
    )
    result = _call(options, store, run, request, module, {"outcome": "invalid"})
    if result is None:
        assert run.id is not None
        got = store.runs.get(run.id)
        return dict(got.output) if got and got.output else {"outcome": "invalid"}
    try:
        spec = validate_spec(result.output, given)
    except ContractError as exc:
        return _finish(
            store,
            run.id,
            "rejected",
            {"outcome": "invalid", "errors": list(exc.errors)},
            str(exc),
        )
    outcome = save_spec(store, run, root, module, spec, given)
    if outcome["outcome"] == "saved" and options.after_save is not None:
        options.after_save(module, run.id)
    return outcome


def save_spec(
    store: Store,
    run: Any,
    root: Path,
    module: str,
    spec: AnalystOutput,
    given: AnalystInput,
) -> dict[str, Any]:
    """Save a valid spec as a draft and finish its run, unless a file it was
    given changed on disk or is gone. In an open write transaction."""
    # every file the agent was given, cited or not, hashed on disk again
    # (not the echo)
    hashes = {f.path: f.sha256 for f in given.files}
    cited = cited_files(spec, given)
    check = [
        ContextFile(path=p, sha256=hashes[p], lines=0)
        for p in sorted({module, *cited, *hashes})
    ]
    changed = ctx.changed_since(root, check)
    if changed:
        gone = [p for p in changed if ctx.disk_hash(root, p) is None]
        if gone:
            why = f"missing: {', '.join(sorted(gone))}"
            return _finish(
                store, run.id, "failed", {"outcome": "missing", "errors": [why]}, why
            )
        why = f"changed while the agent worked: {', '.join(sorted(changed))}"
        return _finish(
            store, run.id, "failed", {"outcome": "stale", "errors": [why]}, why
        )
    rules = [
        RuleInput(
            r.id,
            r.title,
            r.statement,
            r.confidence,
            tuple(
                CitationInput(c.path, c.start_line, c.end_line, hashes[c.path])
                for c in r.citations
            ),
        )
        for r in spec.rules
    ]
    saved = store.specs.save(
        run.project_id,
        module,
        spec.source_sha256,
        run.id,
        ANALYST_OUTPUT,
        spec.model_dump(mode="json"),
        rules,
    )
    return _finish(
        store, run.id, "succeeded", {"outcome": "saved", "spec_id": saved.id}
    )


def _review(
    options: Options, store: Store, run: Any, root: Path, module: str
) -> dict[str, Any]:
    data = dict(run.input)
    spec_id = int(data["spec_id"])
    given = ReviewerInput.model_validate(
        {
            "run_id": run.id,
            "spec": AnalystOutput.model_validate(data["spec"]),
            "files": data["files"],
        }
    )
    request = RunRequest(
        run_id=run.id,
        role="reviewer",
        prompt=_prompt(
            "reviewer",
            {
                "spec": given.spec.model_dump(mode="json"),
                "files": data["files"],
                "sources": data.get("sources", {}),
            },
        ),
        output_schema=ReviewContent.model_json_schema(),
        workdir=root,
        timeout_s=options.timeout_s,
        max_budget_usd=options.max_budget_usd,
    )
    # a failed review keeps its spec: only the review is repeated
    failed = {"outcome": "invalid", "spec_id": spec_id}
    result = _call(options, store, run, request, module, failed)
    if result is None:
        got = store.runs.get(run.id)
        return dict(got.output) if got and got.output else failed
    try:
        review = validate_review(result.output, given)
    except ContractError as exc:
        return _finish(
            store, run.id, "rejected", {**failed, "errors": list(exc.errors)}, str(exc)
        )
    findings = [f.model_dump(mode="json") for f in review.findings]
    store.specs.save_review(spec_id, run.id, review.verdict, REVIEWER_OUTPUT, findings)
    store.specs.set_status(
        spec_id, "accepted" if review.verdict == "accept" else "rejected"
    )
    outcome = {
        "outcome": "accepted" if review.verdict == "accept" else "rejected",
        "spec_id": spec_id,
        "findings": [f"{f.rule_id or f.field}: {f.problem}" for f in review.findings],
    }
    return _finish(store, run.id, "succeeded", outcome)


def _advance(progress: dict[str, Any], outcome: Mapping[str, Any]) -> dict[str, Any]:
    """The module's next state after one agent call."""
    p = dict(progress)
    kind = outcome.get("outcome")
    if kind == "saved":
        p.update(status="review", spec_id=outcome["spec_id"], feedback=[])
    elif kind == "accepted":
        p.update(status="accepted", reason="")
    elif kind == "rejected":
        p["rejected"] += 1
        p["feedback"] = list(outcome.get("findings", []))
        p["status"] = "todo"
        if p["rejected"] >= MAX_REJECTED:
            p.update(status="needs_human", reason=f"{p['rejected']} rejected reviews")
    elif kind == "missing":
        p.update(status="needs_human", reason=str(outcome.get("errors", [""])[0]))
    elif kind == "stale":
        p["stale"] += 1
        p["feedback"] = list(outcome.get("errors", []))
        p["status"] = "todo"  # the next dispatch issues a new context
        if p["stale"] >= MAX_STALE:
            p.update(status="needs_human", reason="the source keeps changing")
    else:  # invalid output, or the agent failed
        p["invalid"] += 1
        p["feedback"] = list(outcome.get("errors", []))
        # an invalid review goes back to review, an invalid spec to the Analyst
        p["status"] = "review" if outcome.get("spec_id") else "todo"
        if p["invalid"] >= MAX_INVALID:
            p.update(status="needs_human", reason=f"{p['invalid']} invalid outputs")
    return p


def _route(state: SpecRunState) -> Any:
    from langgraph.types import Send

    sends = [
        Send(
            "act",
            {
                "module": m,
                "role": "analyst" if p["status"] == "todo" else "reviewer",
                "run_id": p["run_id"],
                "progress": p,
            },
        )
        for m, p in sorted(state.get("modules", {}).items())
        if p.get("run_id") is not None
    ]
    if sends:
        return sends
    return "pause" if state.get("limited") else "approve"


# ---------------------------------------------------------------------------
# Pause and approval
# ---------------------------------------------------------------------------


def _pause(state: SpecRunState) -> SpecRunState:
    from langgraph.types import interrupt

    interrupt({"kind": "limit"})
    return {"limited": False}  # resumed by a later `run` with a higher limit


def summarise(state: Mapping[str, Any]) -> dict[str, Any]:
    by: dict[str, list[str]] = {s: [] for s in ("accepted", "needs_human", "waiting")}
    for m, p in sorted(state.get("modules", {}).items()):
        if p["status"] in by:
            by[p["status"]].append(m)
    return {
        "kind": "approval",
        **by,
        "reasons": {
            m: p["reason"] for m, p in state.get("modules", {}).items() if p["reason"]
        },
    }


def _approve(options: Options) -> Callable[[SpecRunState], SpecRunState]:
    def approve(state: SpecRunState) -> SpecRunState:
        from langgraph.types import interrupt

        summary = summarise(state)
        answer = interrupt(summary)
        if not isinstance(answer, Mapping):
            answer = {"approve": False, "author": "", "reason": "no answer"}
        store = open_store(options.legacy_dir / STATE_DB, backup=False)
        try:
            store.begin_write()
            project = store.projects.get_by_root(
                str(options.legacy_dir.parent.resolve())
            )
            assert project is not None
            root = Path(project.source_root or project.root_path)
            decided: list[str] = []
            stale: list[str] = []
            for m in summary["accepted"]:
                spec = store.specs.get(state["modules"][m]["spec_id"])
                if spec is None:
                    continue
                if not _is_current(store, root, spec):
                    store.specs.set_status(spec.id, "stale")
                    stale.append(m)
                    continue
                store.specs.set_status(
                    spec.id, "approved" if answer.get("approve") else "rejected"
                )
                decided.append(m)
            verdict = "approved" if answer.get("approve") else "rejected"
            body = f"specs {verdict}: {', '.join(decided) or 'none'}."
            if stale:
                body += f" Not decided, the source changed: {', '.join(stale)}."
            store.decisions.add(
                project.id,
                "decision",
                f"{body} Reason: {answer.get('reason', '')}",
                author=str(answer.get("author", "")),
            )
            store.commit()
        finally:
            store.close()
        # after the commit: a file that cannot be written leaves the approval
        written = answer.get("approve") and decided
        errors = (
            spec_views.write_approved(options.legacy_dir, decided) if written else []
        )
        return {
            "approval": {
                **answer,
                "decided": decided,
                "stale": stale,
                "write_errors": errors,
            }
        }

    return approve


# ---------------------------------------------------------------------------
# Running
# ---------------------------------------------------------------------------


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
    once (a blocked wait may not see it, on Windows above all). On Ctrl+C the
    agents are stopped, which Ctrl+C does not reach in their own process
    group, no new call starts, and the KeyboardInterrupt goes on. The stopped
    calls stay `started` in the checkpoint; the next `run` makes them again."""
    failure: list[BaseException] = []

    def work() -> None:
        try:
            graph.invoke(payload, config)
        except BaseException as exc:  # handed to the caller below
            failure.append(exc)

    worker = threading.Thread(target=work, name="legacy-alchemy-run", daemon=True)
    worker.start()
    try:
        while worker.is_alive():
            worker.join(0.2)
    except KeyboardInterrupt:
        stop.set()
        runner.stop()
        while worker.is_alive():
            worker.join(0.2)
        raise
    if failure:
        raise failure[0]


def run_specs(options: Options) -> RunReport:
    """Run the spec workflow of the project in `options.legacy_dir`: resume
    the current run, or start a new one with a new plan. Stops at the
    approval pause, or at the run's call limit. One process at a time
    (RunLocked).

    The limit is saved with the run: `options.max_calls` replaces it, None
    keeps it. A run at its limit makes no call until the limit is raised."""
    from langgraph.types import Command

    budget = CallBudget(options.legacy_dir / CHECKPOINT_DB)
    stop = threading.Event()
    with (
        project_lock(options.legacy_dir),
        _no_tracing(),
        _graph(options, budget, stop) as graph,
    ):
        thread, snapshot, previous = _threads(graph, options)
        config = _config(thread, options)
        pending = _pending(snapshot)
        if any(p.get("kind") == "approval" for p in pending):
            return _report(graph, thread, options, budget)  # waits for `approve`
        if not snapshot.values:
            budget.start(thread, options.max_calls)
        elif options.max_calls is not None:
            budget.set_limit(thread, options.max_calls)
        if any(p.get("kind") == "limit" for p in pending):
            if budget.get(thread).reached:
                return _report(graph, thread, options, budget)
            payload: Any = Command(resume={"continue": True})
        elif snapshot.values:
            payload = None  # resume after a crash or Ctrl+C
        else:
            payload = {"carry": _carry_from(graph, previous, options)}
        _invoke(graph, payload, config, options.runner, stop)
        return _report(graph, thread, options, budget)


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
