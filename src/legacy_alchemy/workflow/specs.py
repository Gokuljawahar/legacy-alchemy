"""The spec workflow on LangGraph (platform-v1 task 17, R6.1 to R6.6).

    plan -> dispatch -> act (one per module, up to --workers at once) -> dispatch
                     -> approve (interrupt) when nothing is left to send

- **plan** reads the index once: the modules, the file dependency graph, its
  call cycles (each one unit) and the waves, dependencies first.
- **dispatch** starts an `agent_runs` row for each module that is ready in the
  current wave, so the run id exists, and is in the checkpoint, before the
  agent starts. A unit that depends on a module needing a human waits.
- **act** makes one agent call (Analyst or Reviewer) for one module,
  validates it against its contract, and saves the result. It is idempotent:
  a run that already finished is read back, never repeated, so a crash between
  saving and checkpointing neither repeats the agent nor adds an attempt.
- **approve** pauses with `interrupt` until `approve_specs` resumes it.

LangGraph provides the parallelism (`Send`, `max_concurrency`), the resume
(`SqliteSaver`), the retries of transient store errors (`RetryPolicy`) and the
pause (`interrupt`). Nothing here is a queue, a lease or a scheduler.

`langgraph` is imported only when a workflow runs. Hosted tracing is off
unless the user sets LEGACY_ALCHEMY_TRACING=1 (R1.3).
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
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
from legacy_alchemy.services.query import STATE_DB, QueryService, load_query
from legacy_alchemy.store import Store, open_store
from legacy_alchemy.store.checkpoints import TransientStoreError, checkpoint_connection
from legacy_alchemy.store.models import CitationInput, RuleInput
from legacy_alchemy.workflow import context as ctx
from legacy_alchemy.workflow.runners import Runner, RunnerError, RunRequest

CHECKPOINT_DB = "workflow.db"
THREAD_ID = "specs"
#: three invalid outputs, two rejected reviews, or three changes of the source
#: while an agent worked, and a module needs a human (R6.6)
MAX_INVALID = 3
MAX_REJECTED = 2
MAX_STALE = 3
PROMPTS = Path(__file__).resolve().parents[1] / "resources" / "agents"

Status = Literal["todo", "review", "accepted", "needs_human", "waiting"]
FINISHED = frozenset({"accepted", "needs_human", "waiting"})


def _merge(
    old: Mapping[str, dict[str, Any]], new: Mapping[str, dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    """Reducer: each module's progress is replaced by its newest version."""
    return {**old, **new}


class SpecRunState(TypedDict, total=False):
    units: list[list[str]]  # each unit: one module, or the files of a cycle
    depends: dict[str, list[int]]  # unit index -> the units it depends on
    waves: list[list[int]]  # unit indexes, dependencies first
    modules: Annotated[dict[str, dict[str, Any]], _merge]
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
    #: tests only: called after a spec is saved and committed, before the
    #: checkpoint (to kill the process exactly there)
    after_save: Callable[[str, int], None] | None = None


def _new_progress() -> dict[str, Any]:
    return {
        "status": "todo",
        "invalid": 0,
        "rejected": 0,
        "stale": 0,
        "feedback": [],
        "run_id": None,
        "spec_id": None,
        "reason": "",
    }


def tracing_off() -> None:
    """Hosted tracing stays off unless the user opts in (R1.3)."""
    if os.environ.get("LEGACY_ALCHEMY_TRACING") == "1":
        return
    for name in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING"):
        os.environ[name] = "false"


# ---------------------------------------------------------------------------
# Steps
# ---------------------------------------------------------------------------


def _plan(options: Options) -> Callable[[SpecRunState], SpecRunState]:
    def plan(state: SpecRunState) -> SpecRunState:
        if state.get("units"):
            return {}  # resumed: the plan is in the checkpoint
        import networkx as nx

        graph = load_query(options.legacy_dir)
        try:
            mods = ctx.modules(graph)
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
        return {
            "units": units,
            "depends": depends,
            "waves": waves,
            "modules": {m: _new_progress() for m in mods},
        }

    return plan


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


def _dispatch(options: Options) -> Callable[[SpecRunState], SpecRunState]:
    def dispatch(state: SpecRunState) -> SpecRunState:
        mods = state["modules"]
        wave = next(
            (
                w
                for w in state["waves"]
                if any(
                    mods[m]["status"] not in FINISHED
                    for u in w
                    for m in state["units"][u]
                )
            ),
            None,
        )
        if wave is None:
            return {}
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
                    if p["status"] == "todo":
                        data = _analyst_data(graph, store, state, unit, m, p)
                        p["run_id"] = _start_run(
                            store, pid, "analyst", ANALYST_INPUT, data
                        )
                    else:  # review
                        data = _reviewer_data(store, p["spec_id"])
                        p["run_id"] = _start_run(
                            store, pid, "reviewer", REVIEWER_INPUT, data
                        )
                        store.specs.set_status(p["spec_id"], "in_review")
                    updates[m] = p
            store.commit()
        finally:
            store.close()
            graph.close()
        return {"modules": updates}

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


def _prompt(name: str, payload: Mapping[str, Any], prefix: str = "") -> str:
    template = (PROMPTS / f"{name}.md").read_text(encoding="utf-8")
    body = json.dumps(payload, indent=1, ensure_ascii=False)
    return template.replace("{rule_id_prefix}", prefix).replace("{input}", body)


def _record_cost(
    store: Store, pid: int, run_id: int, role: str, module: str, usage: Any
) -> None:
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


def _act(options: Options) -> Callable[[ActInput], SpecRunState]:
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
                outcome = (
                    _analyse(options, store, run, root, job["module"])
                    if job["role"] == "analyst"
                    else _review(options, store, run, job["module"])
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
    try:
        result = options.runner.run(request)
    except RunnerError as exc:
        store.begin_write()
        return _finish(
            store,
            run.id,
            "failed",
            {"outcome": "invalid", "errors": [str(exc)]},
            str(exc),
        )
    store.begin_write()  # everything from here on writes
    _record_cost(store, run.project_id, run.id, "analyst", module, result.usage)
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
    # the module and every cited file, hashed on disk again (not the echo)
    hashes = {f.path: f.sha256 for f in given.files}
    cited = cited_files(spec, given)
    check = [ContextFile(path=p, sha256=hashes[p], lines=0) for p in {module, *cited}]
    changed = ctx.changed_since(root, check)
    if changed:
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
    outcome = {"outcome": "saved", "spec_id": saved.id}
    _finish(store, run.id, "succeeded", outcome)
    if options.after_save is not None:
        options.after_save(module, run.id)
    return outcome


def _review(options: Options, store: Store, run: Any, module: str) -> dict[str, Any]:
    data = dict(run.input)
    spec_id = int(data.pop("spec_id"))
    sources = data.pop("sources", {})
    data.pop("module_path", None)
    data.pop("spec_run_id", None)
    given = ReviewerInput.model_validate(
        {
            "run_id": run.id,
            "spec": AnalystOutput.model_validate(data["spec"]),
            "files": data["files"],
        }
    )
    project = store.projects.get(run.project_id)
    assert project is not None
    request = RunRequest(
        run_id=run.id,
        role="reviewer",
        prompt=_prompt(
            "reviewer",
            {
                "spec": given.spec.model_dump(mode="json"),
                "files": data["files"],
                "sources": sources,
            },
        ),
        output_schema=ReviewContent.model_json_schema(),
        workdir=Path(project.source_root or project.root_path),
        timeout_s=options.timeout_s,
        max_budget_usd=options.max_budget_usd,
    )
    try:
        result = options.runner.run(request)
    except RunnerError as exc:
        store.begin_write()
        return _finish(
            store,
            run.id,
            "failed",
            {"outcome": "invalid", "errors": [str(exc)]},
            str(exc),
        )
    store.begin_write()  # everything from here on writes
    _record_cost(store, run.project_id, run.id, "reviewer", module, result.usage)
    try:
        review = validate_review(result.output, given)
    except ContractError as exc:
        return _finish(
            store,
            run.id,
            "rejected",
            {"outcome": "invalid", "errors": list(exc.errors), "spec_id": spec_id},
            str(exc),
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
    return sends or "approve"


def _approve(options: Options) -> Callable[[SpecRunState], SpecRunState]:
    def approve(state: SpecRunState) -> SpecRunState:
        from langgraph.types import interrupt

        summary = summarise(state)
        answer = interrupt(summary)
        if not isinstance(answer, Mapping):
            answer = {"approve": False, "author": "", "reason": "no answer"}
        store = open_store(options.legacy_dir / STATE_DB, backup=False)
        try:
            pid = store.projects.get_by_root(str(options.legacy_dir.parent.resolve()))
            assert pid is not None
            ids = [state["modules"][m]["spec_id"] for m in summary["accepted"]]
            if answer.get("approve"):
                for spec_id in ids:
                    store.specs.set_status(spec_id, "approved")
            verdict = "approved" if answer.get("approve") else "not approved"
            store.decisions.add(
                pid.id,
                "decision",
                f"specs {verdict}: {', '.join(summary['accepted']) or 'none'}. "
                f"Reason: {answer.get('reason', '')}",
                author=str(answer.get("author", "")),
            )
            store.commit()
        finally:
            store.close()
        return {"approval": dict(answer)}

    return approve


def summarise(state: Mapping[str, Any]) -> dict[str, Any]:
    by: dict[str, list[str]] = {s: [] for s in ("accepted", "needs_human", "waiting")}
    for m, p in sorted(state.get("modules", {}).items()):
        if p["status"] in by:
            by[p["status"]].append(m)
    return {
        **by,
        "reasons": {
            m: p["reason"] for m, p in state.get("modules", {}).items() if p["reason"]
        },
    }


# ---------------------------------------------------------------------------
# Running
# ---------------------------------------------------------------------------


def _compile(options: Options, saver: Any) -> Any:
    from langgraph.graph import END, START, StateGraph
    from langgraph.types import RetryPolicy

    # LangGraph's add_node overloads do not type closures like these; Any here only.
    g: Any = StateGraph(SpecRunState)
    g.add_node("plan", _plan(options))
    g.add_node("dispatch", _dispatch(options))
    g.add_node(
        "act",
        _act(options),
        input_schema=ActInput,
        retry_policy=RetryPolicy(max_attempts=3, retry_on=TransientStoreError),
    )
    g.add_node("approve", _approve(options))
    g.add_edge(START, "plan")
    g.add_edge("plan", "dispatch")
    g.add_conditional_edges("dispatch", _route, ["act", "approve"])
    g.add_edge("act", "dispatch")
    g.add_edge("approve", END)
    return g.compile(checkpointer=saver)


@dataclass(frozen=True)
class RunReport:
    """Where the run stopped. `awaiting_approval` holds the summary shown at
    the approval pause."""

    modules: dict[str, dict[str, Any]]
    awaiting_approval: dict[str, Any] | None
    approval: dict[str, Any] | None


def _run(options: Options, value: Any) -> RunReport:
    from langgraph.checkpoint.sqlite import SqliteSaver

    tracing_off()
    conn = checkpoint_connection(options.legacy_dir / CHECKPOINT_DB)
    try:
        saver = SqliteSaver(conn)
        graph = _compile(options, saver)
        config: dict[str, Any] = {
            "configurable": {"thread_id": THREAD_ID},
            "max_concurrency": max(1, options.workers),
            "recursion_limit": 10_000,
        }
        if value is None and graph.get_state(config).next == ():
            value = {}  # nothing to resume: a new run
        graph.invoke(value, config)
        snapshot = graph.get_state(config)
        pending = [
            i.value for t in snapshot.tasks for i in getattr(t, "interrupts", ())
        ]
        values = snapshot.values
        return RunReport(
            dict(values.get("modules", {})),
            pending[0] if pending else None,
            values.get("approval"),
        )
    finally:
        conn.close()


def run_specs(options: Options) -> RunReport:
    """Run, or resume after a crash, the spec workflow of the project in
    `options.legacy_dir`. Stops at the approval pause."""
    return _run(options, None)


def approve_specs(
    options: Options, *, approve: bool, author: str, reason: str
) -> RunReport:
    """Answer the approval pause."""
    from langgraph.types import Command

    return _run(
        options,
        Command(resume={"approve": approve, "author": author, "reason": reason}),
    )
