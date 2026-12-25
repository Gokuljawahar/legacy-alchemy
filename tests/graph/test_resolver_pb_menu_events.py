"""PowerBuilder: `call super::create` in menu items, and events are never
overloaded.

Facts are hand-written in the shape QueryDrivenParser produces for
src/legacy_alchemy/languages/powerbuilder/fixtures/menu_owners.srm.
"""

from __future__ import annotations

from legacy_alchemy.core.model import CallSite, ParsedFile, ParsedProject, Span, Unit
from legacy_alchemy.graph.resolver import ResolvedProject, resolve

from .helpers import expect, one


def unit(
    kind: str,
    qname: str,
    parent: str,
    line: int,
    path: str,
    bases: tuple[str, ...] = (),
    params: tuple[str, ...] | None = None,
) -> Unit:
    name = qname.split(".")[-1].split("#")[0]
    return Unit(
        kind,
        name,
        qname,
        Span(path, line, line + 3),
        parent,
        bases=bases,
        parameters=params,
    )


def pfile(path: str, units: list[Unit], calls: tuple[CallSite, ...] = ()) -> ParsedFile:
    module = Unit("module", path.split(".")[0], path, Span(path, 1, 900), None)
    return ParsedFile(
        path=path,
        language="powerbuilder",
        lines=900,
        entities=(module, *units),
        calls=calls,
    )


def run(*files: ParsedFile) -> ResolvedProject:
    return resolve(ParsedProject(root=".", files=files))


B = "m_base.srm"
M_BASE = pfile(
    B,
    [
        unit("object", "M_BASE", B, 1, B, ("MENU",)),
        unit("event", "M_BASE.CREATE", "M_BASE", 10, B),
    ],
)


def super_create(caller: str, line: int) -> CallSite:
    return CallSite(caller, "CREATE", line, qualifier="SUPER", names_event=True)


P = "m_demo.srm"
M_DEMO = pfile(
    P,
    [
        unit("object", "M_DEMO", P, 1, P, ("M_BASE",)),
        unit("event", "M_DEMO.CREATE", "M_DEMO", 18, P),
        unit("control", "M_DEMO.M_NEW", "M_DEMO", 30, P, ("MENU",)),
        unit("event", "M_DEMO.M_NEW.CREATE", "M_DEMO.M_NEW", 48, P),
        # `on m_inherited.create` for an item the file does not declare
        unit("event", "M_INHERITED.CREATE", P, 58, P),
    ],
    (
        super_create("M_DEMO.CREATE", 20),
        super_create("M_DEMO.M_NEW.CREATE", 49),
        super_create("M_INHERITED.CREATE", 59),
    ),
)


def test_super_create_in_the_menu_reaches_the_ancestor_menu() -> None:
    expect(
        one(run(M_DEMO, M_BASE), "CALLS", "M_DEMO.CREATE", "CREATE"),
        "exact",
        "super-call",
        "m_base.srm::M_BASE.CREATE",
    )


def test_super_create_in_an_item_does_not_reach_the_menus_ancestor() -> None:
    # m_new is `from menu`: its ancestor is the system class
    expect(
        one(run(M_DEMO, M_BASE), "CALLS", "M_DEMO.M_NEW.CREATE", "CREATE"),
        "unresolved",
        "ancestor-not-in-project",
    )


def test_super_create_where_the_owner_is_not_declared_is_not_guessed() -> None:
    expect(
        one(run(M_DEMO, M_BASE), "CALLS", "M_INHERITED.CREATE", "CREATE"),
        "unresolved",
        "owner-not-declared",
    )


W = "w.srw"
WB = "w_base.srw"


def windows(*calls: CallSite, extra: tuple[Unit, ...] = ()) -> tuple[ParsedFile, ...]:
    base = pfile(
        WB,
        [
            unit("object", "W_BASE", WB, 1, WB, ("WINDOW",)),
            unit("event", "W_BASE.UE_X", "W_BASE", 10, WB, params=("string",)),
        ],
    )
    w = pfile(
        W,
        [
            unit("object", "W", W, 1, W, ("W_BASE",)),
            unit("event", "W.UE_X", "W", 10, W, params=("long",)),
            unit("function", "W.OF_RUN", "W", 30, W, params=()),
            *extra,
        ],
        calls,
    )
    return w, base


def test_an_event_call_goes_to_the_nearest_event_not_ambiguous() -> None:
    call = CallSite(
        "W.OF_RUN", "UE_X", 31, qualifier="THIS", arg_count=1, names_event=True
    )
    expect(
        one(run(*windows(call)), "CALLS", "W.OF_RUN", "UE_X"),
        "exact",
        "own-member",
        "w.srw::W.UE_X",
    )


def test_trigger_event_goes_to_the_nearest_event() -> None:
    call = CallSite("W.OF_RUN", "UE_X", 31, form="literal")
    expect(
        one(run(*windows(call)), "CALLS", "W.OF_RUN", "UE_X"),
        "heuristic",
        "event-by-name",
        "w.srw::W.UE_X",
    )


def test_an_event_call_ignores_a_function_of_the_same_name() -> None:
    call = CallSite(
        "W.OF_RUN", "OF_X", 31, qualifier="THIS", arg_count=0, names_event=True
    )
    files = windows(
        call,
        extra=(
            unit("function", "W.OF_X", "W", 50, W, params=()),
            unit("event", "W.OF_X#2", "W", 60, W),
        ),
    )
    expect(
        one(run(*files), "CALLS", "W.OF_RUN", "OF_X"),
        "exact",
        "own-member",
        "w.srw::W.OF_X#2",
    )
