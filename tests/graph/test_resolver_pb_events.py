"""PowerBuilder: a call reaches an event only when it is written as one.

PowerScript calls a function unless the call says `Event` (`this.Event
ue_save()`), is a `CALL ancestor::event` statement, or names the event in a
string (`TriggerEvent(this, "ue_save")`). A plain `Close(this)` in a window
with a `close` event calls the system function Close, never the event
(pfc_w_statusbar.srw:186, w_r_analyzer.srw:64).

Facts are hand-written in the shape QueryDrivenParser produces.
"""

from __future__ import annotations

from pathlib import Path

from legacy_alchemy.core.model import CallSite, ParsedFile, ParsedProject, Span, Unit
from legacy_alchemy.graph.resolver import ResolvedProject, resolve

from .helpers import edges_from, expect, one

Member = tuple[str, str, int, tuple[str, ...] | None]  # kind, qname, line, params


def pb(
    path: str,
    name: str,
    base: str,
    members: list[Member],
    calls: tuple[CallSite, ...] = (),
) -> ParsedFile:
    entities = [
        Unit("module", Path(path).stem, path, Span(path, 1, 900), None),
        Unit("object", name, name, Span(path, 1, 899), path, bases=(base,)),
    ]
    for kind, qname, start, params in members:
        short = qname.split(".")[-1].split("#")[0]
        entities.append(
            Unit(
                kind,
                short,
                qname,
                Span(path, start, start + 9),
                name,
                parameters=params,
            )
        )
    return ParsedFile(
        path=path,
        language="powerbuilder",
        lines=900,
        entities=tuple(entities),
        calls=calls,
    )


def run(*files: ParsedFile) -> ResolvedProject:
    return resolve(ParsedProject(root=".", files=files))


W_BASE = pb(
    "w_base.srw",
    "W_BASE",
    "WINDOW",
    [("event", "W_BASE.OPEN", 10, None), ("event", "W_BASE.UE_SAVE", 30, None)],
)

MEMBERS: list[Member] = [
    ("event", "W_A.OPEN", 10, None),
    ("event", "W_A.CLOSE", 30, None),
    ("event", "W_A.UE_SAVE", 50, None),
    ("function", "W_A.OF_RUN", 70, ()),
]


def window(*calls: CallSite) -> ParsedFile:
    return pb("w_a.srw", "W_A", "W_BASE", MEMBERS, calls)


def test_a_plain_call_does_not_reach_an_event_of_that_name() -> None:
    # Close(this) is the system function, not the window's close event
    r = run(window(CallSite("W_A.OF_RUN", "CLOSE", 71, arg_count=1)), W_BASE)
    expect(one(r, "CALLS", "W_A.OF_RUN", "CLOSE"), "unresolved", "not-in-project")


def test_a_plain_qualified_call_does_not_reach_an_event() -> None:
    r = run(
        window(CallSite("W_A.OF_RUN", "UE_SAVE", 71, qualifier="THIS", arg_count=0)),
        W_BASE,
    )
    expect(one(r, "CALLS", "W_A.OF_RUN", "UE_SAVE"), "unresolved", "not-in-project")


def test_a_call_with_the_event_keyword_reaches_the_event() -> None:
    r = run(
        window(
            CallSite(
                "W_A.OF_RUN",
                "UE_SAVE",
                71,
                qualifier="THIS",
                arg_count=0,
                names_event=True,
            )
        ),
        W_BASE,
    )
    edge = one(r, "CALLS", "W_A.OF_RUN", "UE_SAVE")
    assert edge.dst_id == "w_a.srw::W_A.UE_SAVE", edge


def test_call_super_still_reaches_the_ancestor_event() -> None:
    r = run(
        window(CallSite("W_A.OPEN", "OPEN", 11, qualifier="SUPER", names_event=True)),
        W_BASE,
    )
    expect(
        one(r, "CALLS", "W_A.OPEN", "OPEN"),
        "exact",
        "super-call",
        "w_base.srw::W_BASE.OPEN",
    )


def test_open_window_connects_the_window_and_not_the_own_open_event() -> None:
    # Open(w_b) in w_a's open event: one call to the system function Open,
    # one to the window w_b (scope "program")
    w_b = pb("w_b.srw", "W_B", "WINDOW", [("event", "W_B.OPEN", 10, None)])
    r = run(
        window(
            CallSite("W_A.OPEN", "OPEN", 12, arg_count=1),
            CallSite("W_A.OPEN", "W_B", 12, scope="program"),
        ),
        W_BASE,
        w_b,
    )
    expect(one(r, "CALLS", "W_A.OPEN", "W_B"), "exact", "open-object", "w_b.srw::W_B")
    targets = [e.dst_id for e in edges_from(r, "CALLS", "W_A.OPEN", "OPEN")]
    assert targets == [None], targets


def test_a_plain_call_picks_the_function_when_an_event_shares_its_name() -> None:
    f = pb(
        "w_c.srw",
        "W_C",
        "WINDOW",
        [
            ("event", "W_C.OF_X", 10, None),
            ("function", "W_C.OF_X#2", 30, ()),
            ("function", "W_C.OF_RUN", 50, ()),
        ],
        (CallSite("W_C.OF_RUN", "OF_X", 51, arg_count=0),),
    )
    expect(
        one(run(f), "CALLS", "W_C.OF_RUN", "OF_X"),
        "exact",
        "own-member",
        "w_c.srw::W_C.OF_X#2",
    )
