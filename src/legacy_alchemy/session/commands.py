"""The commands of the session. `/help` is made from the table at the end."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from legacy_alchemy.services.coverage import Coverage, coverage
from legacy_alchemy.services.indexing import index_project
from legacy_alchemy.services.query import (
    STATE_DB,
    CodePart,
    Link,
    NoIndex,
    QueryService,
    UnitRef,
    open_query,
)
from legacy_alchemy.services.specs import MARKER, open_specs
from legacy_alchemy.session.events import ConfirmNeeded, Table, Text, count
from legacy_alchemy.session.project import named
from legacy_alchemy.store import open_store
from legacy_alchemy.workflow.run import (
    NothingToApprove,
    RunReport,
    approve_specs,
    current_run,
    run_specs,
)
from legacy_alchemy.workflow.stages.specs import (
    FINISHED,
    MAX_CALLS_PER_MODULE,
    Options,
    preview,
    spec_versions,
)

if TYPE_CHECKING:
    from legacy_alchemy.session.engine import Question, Session

#: more rows than this are counted, not shown
MANY = 30


class UserError(Exception):
    """Something the user can put right; the message says how."""


@dataclass(frozen=True)
class Command:
    run: Callable[[Session, str], Question | None]
    help: str
    argument: str = ""
    #: may start agents
    costs: bool = False
    #: takes long; one of these runs at a time
    background: bool = False


# -- facts from the graph: no agent, no cost ---------------------------------


def _find(graph: QueryService, command: str, name: str) -> UnitRef | Table:
    """The one unit called *name*, or a table of all of them. Never a guess."""
    if not name:
        raise UserError(f"Name a unit: `/{command} <name>`.")
    path, _, inner = name.rpartition(":")
    found = graph.find_units(inner, limit=1000)
    if path:
        found = [u for u in found if u.path == path.replace("\\", "/")]
    wanted = inner.lower()
    exact = [u for u in found if wanted in (u.name.lower(), u.qualified_name.lower())]
    found = exact or found
    # a file and the unit in it can have one name; the unit is meant
    found = [u for u in found if u.kind != "module"] or found
    if not found:
        raise UserError(f"No unit is called `{name}`. `/rules` searches the specs.")
    if len(found) == 1:
        return found[0]
    rows = _some((u.kind, f"{u.path}:{u.qualified_name}", u.location) for u in found)
    title = f"{len(found)} units match. Name one, as in `/{command} {rows[0][1]}`"
    return Table(title, ("Kind", "Name", "Where"), rows)


def _some(rows: Iterable[tuple[str, ...]]) -> tuple[tuple[str, ...], ...]:
    every = list(rows)
    if len(every) <= MANY:
        return tuple(every)
    rest = (f"… and {len(every) - MANY} more", *[""] * (len(every[0]) - 1))
    return (*every[:MANY], rest)


def _link(link: Link, path: str) -> tuple[str, ...]:
    name = link.unit.qualified_name if link.unit else link.ref
    sure = {"exact": "", "heuristic": f"~ likely: {link.reason}"}
    return (
        name,
        f"{path}:{link.line}",
        sure.get(link.resolution, f"? not connected: {link.reason}"),
    )


def callers(s: Session, name: str) -> None:
    with open_query(s.legacy_dir) as graph:
        unit = _find(graph, "callers", name)
        if isinstance(unit, Table):
            return s.emit(unit)
        rows = [_link(c, c.unit.path) for c in graph.callers(unit.node_id) if c.unit]
    if not rows:
        return s.emit(Text(f"No known caller of `{unit.qualified_name}`."))
    title = f"Callers of {unit.qualified_name}"
    s.emit(Table(title, ("Unit", "Where", "How sure"), _some(rows)))


def callees(s: Session, name: str) -> None:
    with open_query(s.legacy_dir) as graph:
        unit = _find(graph, "callees", name)
        if isinstance(unit, Table):
            return s.emit(unit)
        rows = [_link(c, unit.path) for c in graph.callees(unit.node_id)]
    if not rows:
        return s.emit(Text(f"`{unit.qualified_name}` calls nothing."))
    title = f"Called by {unit.qualified_name}"
    s.emit(Table(title, ("Unit", "Where", "How sure"), _some(rows)))


def impact(s: Session, name: str) -> None:
    with open_query(s.legacy_dir) as graph:
        unit = _find(graph, "impact", name)
        if isinstance(unit, Table):
            return s.emit(unit)
        found = graph.impact(unit.node_id)
    rows = [("Certain", u.qualified_name, u.location) for u in found.certain]
    rows += [("~ Likely", u.qualified_name, u.location) for u in found.likely]
    title = f"Affected when {unit.qualified_name} changes: "
    title += f"{len(found.certain)} certain, {len(found.likely)} likely"
    if rows:
        s.emit(Table(title, ("", "Unit", "Where"), _some(rows)))
    else:
        s.emit(Text(f"Nothing known depends on `{unit.qualified_name}`."))
    if found.blind_spots:
        spots = "\n".join(f"- {spot}" for spot in found.blind_spots[:MANY])
        s.emit(Text(f"What the graph cannot see:\n\n{spots}"))


# -- specs -------------------------------------------------------------------


def status(s: Session, _argument: str) -> None:
    with open_specs(s.legacy_dir) as views:
        modules = views.overview()
    done = sum(m.state == "accepted" for m in modules)
    rows = tuple(
        (
            m.module_path,
            m.language or "—",
            m.state,
            str(m.rules),
            m.reason or "; ".join(m.findings),
        )
        for m in modules
    )
    title = f"{done} of {len(modules)} modules accepted"
    s.emit(Table(title, ("Module", "Lang", "Spec", "Rules", "Why"), rows))


def problems(s: Session, _argument: str) -> None:
    with open_query(s.legacy_dir) as graph:
        partial = graph.partial_files()
    if not partial:
        return s.emit(Text("Every file could be read completely."))
    title = (
        f"{count(len(partial), 'file')} could not be read completely. What is in them "
    )
    title += "and not shown elsewhere is unknown, not absent."
    s.emit(Table(title, ("Where", "Why"), tuple(partial.items())))


def gaps(s: Session, name: str) -> None:
    with open_specs(s.legacy_dir) as views:
        found = coverage(views)
        module = views.find(name) or name.replace("\\", "/")
    if not found:
        return s.emit(
            Text("There is no code to check yet. `/index <folder>` reads it.")
        )
    if name:
        one = next((c for c in found if c.module_path == module), None)
        if one is None:
            raise UserError(f"There is no file `{name}`. `/status` lists the modules.")
        return _gaps_of(s, one)
    checked = [c for c in found if c.state == "checked"]
    missed = sum(len(c.uncited) for c in checked)
    if missed:
        rows = [
            (c.module_path, _not_cited(c), _some_of(c.uncited))
            for c in sorted(checked, key=lambda c: -len(c.uncited))
            if c.uncited
        ]
        title = f"{missed} of {count(sum(c.parts for c in checked), 'part')} "
        title += "are in no rule. /gaps <module> lists them"
        s.emit(Table(title, ("Module", "Missing", "For example"), _some(rows)))
    elif checked:
        s.emit(Text(f"Every part of {count(len(checked), 'module')} is in a rule."))
    unknown = []
    for state, words in (("no spec", "no spec yet"), ("outdated", "an outdated spec")):
        if n := sum(c.state == state for c in found):
            unknown.append(f"- {count(n, 'module')} with {words}")
    if odd := Counter(c.language for c in found if c.state == "unknown"):
        kinds = ", ".join(f"{n} {name}" for name, n in named(odd).items())
        files = count(odd.total(), "file")
        unknown.append(f"- {files} with nothing it could recognise as code: {kinds}")
    if n := sum(bool(c.unread) and c.state != "unknown" for c in found):
        unknown.append(f"- {count(n, 'module')} not read completely, see `/problems`")
    if unknown:
        s.emit(Text("Not checked, or only in part:\n\n" + "\n".join(unknown)))


def _not_cited(c: Coverage) -> str:
    return f"{len(c.uncited)} of {c.parts}"


def _short(part: CodePart) -> str:
    """Without the program or window, which the table names already."""
    return part.name.partition(".")[2] or part.name


def _known(part: CodePart) -> str:
    """ "writes ACCTFILE; calls CALC-FEE, LOG-ERROR" """
    by_verb: dict[str, list[str]] = {}
    for verb, _, what in (d.partition(" ") for d in part.does):
        by_verb.setdefault(verb, []).append(what)
    return "; ".join(f"{verb} {', '.join(what)}" for verb, what in by_verb.items())


def _some_of(parts: tuple[CodePart, ...]) -> str:
    return ", ".join(_short(p) for p in parts[:3]) + (" …" if parts[3:] else "")


def _gaps_of(s: Session, c: Coverage) -> None:
    if c.state == "unknown":
        raise UserError(f"`{c.module_path}` can not be checked: {c.unread}.")
    if c.state != "checked":
        what = "no spec yet" if c.state == "no spec" else "an outdated spec"
        raise UserError(f"`{c.module_path}` has {what}. `/specs {c.module_path}`")
    if c.uncited:
        rows = _some((_short(p), p.lines, _known(p)) for p in c.uncited)
        title = f"{_not_cited(c)} parts of {c.module_path} are in no rule"
        s.emit(Table(title, ("Part", "Lines", "Known calls and data"), rows))
        s.emit(Text("Some need no rule, such as opening a file. Look at the others."))
    else:
        s.emit(Text(f"Every part of `{c.module_path}` is in a rule."))
    if c.unread:
        s.emit(Text(f"There may be more: the file has {c.unread}."))


def spec(s: Session, name: str) -> None:
    with open_specs(s.legacy_dir) as views:
        module = views.find(name)
        found = views.current(module) if module else None
        text = views.render(found) if found else ""
    if not text:
        raise UserError(f"There is no spec for `{name}`. `/status` lists the modules.")
    s.emit(Text(text.removeprefix(MARKER + "\n")))


def rules(s: Session, text: str) -> None:
    if not text:
        raise UserError("Say what to look for: `/rules <text>`.")
    with open_specs(s.legacy_dir) as views:
        hits = [h for h in views.search_specs(text) if h["kind"] == "rule"]
    if not hits:
        return s.emit(Text(f"No rule mentions “{text}”."))
    rows = _some((h["where"], h["match"]) for h in hits)
    s.emit(Table(f"Rules that mention “{text}”", ("Rule", "Statement"), rows))


# -- work --------------------------------------------------------------------


def index(s: Session, folder: str) -> None:
    source = s.project / folder
    if not folder:
        try:
            with open_query(s.legacy_dir) as graph:
                source = graph.source_root
        except NoIndex:
            pass
    if not source.is_dir():
        raise UserError(f"There is no folder `{source}`.")
    with open_store(s.legacy_dir / STATE_DB) as store:
        done = index_project(store, source.resolve(), project_root=s.project)
    with open_query(s.legacy_dir) as graph:
        stats, partial = graph.stats(), graph.partial_files()
    if not stats["files"]:
        raise UserError(f"No file of a supported legacy language in `{source}`.")
    languages = ", ".join(
        f"{name} {n}" for name, n in named(stats["languages"]).items()
    )
    lost = stats["calls_seen"] - stats["calls_resolved"]
    lines = [
        f"{count(stats['files'], 'file')}: {languages}. {len(done.parsed)} new or "
        f"changed.",
        f"{stats['symbols']} units. {stats['calls_resolved']} calls connected, "
        f"{lost} not.",
    ]
    if partial:
        lines.append(f"{count(len(partial), 'file')} could not be read completely:")
        lines.append(
            "\n".join(f"- `{p}`: {w}" for p, w in list(partial.items())[:MANY])
        )
    s.emit(Text("\n\n".join(lines)))


def _run(s: Session, options: Options) -> None:
    s.agents = True
    try:
        s.report = run_specs(replace(options, on_event=s.emit), stop=s.stop)
    finally:
        s.agents = False


def _confirm(
    s: Session, options: Options, modules: int, limit: int | None
) -> Question | None:
    """Run now if the user knows that it costs money, else ask. *limit* is how
    many calls the run may still make."""
    from legacy_alchemy.session.engine import Question

    if s.stop.is_set():
        s.emit(Text("Stopped before any agent started."))
        return None
    if s.cost_agreed or not modules:
        _run(s, options)
        return None
    calls = modules * MAX_CALLS_PER_MODULE
    if limit is not None:
        calls = min(calls, limit)
    ask = f"This starts agents ({options.runner.name}), which use your subscription. "
    ask += f"{count(modules, 'module')}, at most {count(calls, 'call')}. Continue?"

    def agreed() -> None:
        s.cost_agreed = True
        _run(s, options)

    return Question(ConfirmNeeded(ask, modules, calls), agreed)


def specs(s: Session, path: str) -> Question | None:
    options = replace(s.new_options(), path=path)
    run = current_run(options)
    if run is not None:
        if path:
            s.emit(Text(f"{run.thread} is not finished. It goes on with its modules."))
        return _go_on(s, options, run)
    plan = preview(options)
    if not plan.modules:
        raise UserError(f"No module is under `{path or s.project}`.")
    if plan.added:
        names = "\n".join(f"- `{m}`" for m in plan.added[:MANY])
        more = f"{len(plan.added)} more, because the others depend on them:\n\n{names}"
        s.emit(Text(more))
    if not plan.todo and not plan.undecided:
        s.emit(Text("Every one of these specs is approved and current."))
        return None
    return _confirm(s, options, len(plan.todo), options.max_calls)


def _go_on(s: Session, options: Options, run: RunReport) -> Question | None:
    limit = run.max_calls if options.max_calls is None else options.max_calls
    rest = None if limit is None else max(0, limit - run.calls)
    if run.awaiting_approval is not None:
        s.emit(Text(f"{run.thread} waits for `/approve` or `/reject <reason>`."))
    elif run.limit_reached and not rest:
        s.emit(
            Text(
                f"{run.thread} stopped at its limit of {limit} calls. "
                "`/continue <number>` goes on with a higher one."
            )
        )
    elif run.modules:
        left = sum(p["status"] not in FINISHED for p in run.modules.values())
        return _confirm(s, options, left, rest)
    else:  # stopped before its plan was made
        return _confirm(s, options, len(preview(options).todo), rest)
    _run(s, options)  # starts no agent: it only reports where the run stands
    return None


def go_on(s: Session, limit: str) -> Question | None:
    options = s.new_options()
    if limit:
        if not limit.isdigit() or int(limit) < 1:
            raise UserError("The limit is a number of calls: `/continue 50`.")
        options = replace(options, max_calls=int(limit))
    run = current_run(options)
    if run is None:
        raise UserError("No run is unfinished. `/specs` starts one.")
    return _go_on(s, options, run)


def stop(s: Session, _argument: str) -> None:
    if s.wait(0):
        raise UserError("Nothing is running.")
    s.stop.set()
    if s.agents:
        s.emit(Text("Stopping. `/continue` goes on later; nothing is paid for twice."))
    else:
        s.emit(Text(f"`{s.busy}` ends by itself in a moment."))


def _decide(s: Session, approve: bool, reason: str) -> Question:
    from legacy_alchemy.session.engine import Question

    options = s.new_options()
    run = current_run(options)
    if run is None or run.awaiting_approval is None:
        raise UserError("Nothing waits for approval.")
    # a mapping of what is shown: the decision is for exactly this
    shown = spec_versions(options, run.modules)
    waiting = run.awaiting_approval
    with open_specs(s.legacy_dir) as views:
        missing = {c.module_path: c for c in coverage(views) if c.uncited}

    def note(module: str, current: bool) -> str:
        if not current:
            return "changed since, not decided"
        c = missing.get(module)
        return f"{_not_cited(c)} parts not cited, see /gaps {module}" if c else ""

    rows = [(m, count(v.rules, "rule"), note(m, v.current)) for m, v in shown.items()]
    for state, word in (("needs_human", "needs you"), ("waiting", "waiting")):
        rows += [(m, word, run.reasons.get(m, "")) for m in waiting[state]]
    s.emit(
        Table(f"{run.thread} waits for you", ("Module", "Spec", "Note"), tuple(rows))
    )

    def decide() -> Question | None:
        now = current_run(options)
        if now is None or spec_versions(options, now.modules) != shown:
            s.emit(Text("Something changed since this was shown. Look again."))
            return _decide(s, approve, reason)
        try:
            s.report = approve_specs(
                options, approve=approve, author=s.author, reason=reason
            )
        except NothingToApprove as exc:
            raise UserError("Nothing waits for approval.") from exc
        done: dict[str, Any] = s.report.approval or {}
        word = "Approved" if approve else "Rejected"
        lines = [f"{word}: {len(done.get('decided', []))} specs."]
        if done.get("stale"):
            lines.append(f"Not decided, changed: {', '.join(done['stale'])}.")
        lines += done.get("write_errors", [])
        return s.emit(Text("\n\n".join(lines)))

    ready = sum(v.current for v in shown.values())
    verb = "Approve" if approve else "Reject"
    return Question(ConfirmNeeded(f"{verb} these {ready} specs?"), decide)


def approve(s: Session, reason: str) -> Question:
    return _decide(s, True, reason)


def reject(s: Session, reason: str) -> Question:
    if not reason:
        raise UserError("Give a reason, the agents work with it: `/reject <reason>`.")
    return _decide(s, False, reason)


def show_help(s: Session, _argument: str) -> None:
    rows = tuple(
        (f"/{name} {c.argument}".rstrip(), c.help, "starts agents" if c.costs else "")
        for name, c in s.commands.items()
    )
    s.emit(Table("Commands", ("Command", "What it does", ""), rows))


COMMANDS: dict[str, Command] = {
    "index": Command(index, "read the source code", "[folder]", background=True),
    "specs": Command(
        specs, "write and review specs", "[path]", costs=True, background=True
    ),
    "stop": Command(stop, "stop the agents"),
    "continue": Command(
        go_on,
        "go on with a stopped run",
        "[call limit]",
        costs=True,
        background=True,
    ),
    "approve": Command(approve, "accept the specs", "[reason]", background=True),
    "reject": Command(reject, "send the specs back", "<reason>", background=True),
    "status": Command(status, "where every module stands"),
    "spec": Command(spec, "read a spec", "<module>"),
    "gaps": Command(gaps, "code that no rule mentions", "[module]"),
    "rules": Command(rules, "search the rules", "<text>"),
    "callers": Command(callers, "who calls a unit", "<unit>"),
    "callees": Command(callees, "what a unit calls", "<unit>"),
    "impact": Command(impact, "what a change affects", "<unit>"),
    "problems": Command(problems, "files that could not be read completely"),
    "help": Command(show_help, "this list"),
}
