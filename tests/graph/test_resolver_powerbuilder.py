"""PowerBuilder resolver strategy: ancestors, events and member calls (task 7).

Facts are written by hand in the shape QueryDrivenParser produces (names
upper-cased), so these tests need no grammar. The last test parses the fixture
for real when the PowerBuilder grammar is built.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from legacy_alchemy import grammars
from legacy_alchemy.core.model import CallSite, ParsedFile, ParsedProject, Span, Unit
from legacy_alchemy.graph.resolver import ResolvedProject, resolve
from legacy_alchemy.languages import find_languages
from legacy_alchemy.parsers.project import parse_project

from .helpers import expect, one

LANGUAGES = Path(__file__).parents[2] / "src" / "legacy_alchemy" / "languages"
FIXTURE = LANGUAGES / "powerbuilder" / "fixtures" / "basic.srw"


def pb_object(
    path: str,
    name: str,
    base: str,
    units: list[tuple[str, str, int, int, tuple[str, ...]]] = (),  # type: ignore[assignment]
    calls: tuple[CallSite, ...] = (),
) -> ParsedFile:
    """One object. units: (kind, qualified name, start, end, bases)."""
    entities = [
        Unit("module", Path(path).stem, path, Span(path, 1, 100), None),
        Unit("object", name, name, Span(path, 1, 99), path, bases=(base,)),
    ]
    for kind, qname, start, end, bases in units:
        parent, _, short = qname.rpartition(".")
        entities.append(
            Unit(kind, short, qname, Span(path, start, end), parent, bases=bases)
        )
    return ParsedFile(
        path=path,
        language="powerbuilder",
        lines=100,
        entities=tuple(entities),
        calls=calls,
    )


def run(*files: ParsedFile) -> ResolvedProject:
    return resolve(ParsedProject(root=".", files=files))


def c(caller: str, target: str, line: int, **kw: object) -> CallSite:
    return CallSite(caller, target, line, **kw)  # type: ignore[arg-type]


SHEET = pb_object(
    "w_sheet.srw",
    "W_SHEET",
    "WINDOW",
    [
        ("event", "W_SHEET.OPEN", 10, 12, ()),
        ("function", "W_SHEET.OF_SAVE", 20, 30, ()),
        ("function", "W_SHEET.OF_LOG", 31, 40, ()),
    ],
)
U_DW = pb_object(
    "u_dw.sru",
    "U_DW",
    "DATAWINDOW",
    [("event", "U_DW.CLICKED", 5, 9, ()), ("function", "U_DW.OF_FILTER", 10, 20, ())],
)


def orders(*calls: CallSite) -> ParsedFile:
    return pb_object(
        "w_orders.srw",
        "W_ORDERS",
        "W_SHEET",
        [
            ("event", "W_ORDERS.OPEN", 10, 15, ()),
            ("function", "W_ORDERS.OF_RESET", 16, 25, ()),
            ("event", "W_ORDERS.UE_SAVE", 26, 30, ()),
            ("control", "W_ORDERS.DW_1", 40, 60, ("U_DW",)),
            ("event", "W_ORDERS.DW_1.CLICKED", 45, 55, ()),
            ("control", "W_ORDERS.CB_OK", 61, 80, ("COMMANDBUTTON",)),
            ("event", "W_ORDERS.CB_OK.CLICKED", 65, 75, ()),
        ],
        calls,
    )


# ---------------------------------------------------------------------------
# INHERITS
# ---------------------------------------------------------------------------


def test_ancestor_in_the_project_is_exact() -> None:
    r = run(orders(), SHEET, U_DW)
    expect(
        one(r, "INHERITS", "W_ORDERS", "W_SHEET"),
        "exact",
        "ancestor",
        "w_sheet.srw::W_SHEET",
    )
    expect(
        one(r, "INHERITS", "W_ORDERS.DW_1", "U_DW"),
        "exact",
        "ancestor",
        "u_dw.sru::U_DW",
    )


def test_system_class_ancestor_is_not_in_the_project() -> None:
    r = run(orders(), SHEET, U_DW)
    expect(
        one(r, "INHERITS", "W_ORDERS.CB_OK", "COMMANDBUTTON"),
        "unresolved",
        "ancestor-not-in-project",
    )


def test_two_objects_with_one_name_make_the_ancestor_ambiguous() -> None:
    other = pb_object("lib2/w_sheet.srw", "W_SHEET", "WINDOW")
    r = run(orders(), SHEET, other)
    edge = one(r, "INHERITS", "W_ORDERS", "W_SHEET")
    expect(edge, "unresolved", "ambiguous-ancestor")
    assert len(edge.candidates) == 2


# ---------------------------------------------------------------------------
# super::, own and inherited members
# ---------------------------------------------------------------------------


def test_super_call_goes_to_the_ancestors_event() -> None:
    r = run(orders(c("W_ORDERS.OPEN", "OPEN", 11, qualifier="SUPER")), SHEET)
    expect(
        one(r, "CALLS", "W_ORDERS.OPEN", "OPEN"),
        "exact",
        "super-call",
        "w_sheet.srw::W_SHEET.OPEN",
    )


def test_super_call_from_a_control_uses_the_controls_ancestor() -> None:
    call = c("W_ORDERS.DW_1.CLICKED", "CLICKED", 46, qualifier="SUPER")
    r = run(orders(call), SHEET, U_DW)
    expect(
        one(r, "CALLS", "W_ORDERS.DW_1.CLICKED", "CLICKED"),
        "exact",
        "super-call",
        "u_dw.sru::U_DW.CLICKED",
    )


def test_super_call_without_the_ancestor_in_the_project() -> None:
    r = run(orders(c("W_ORDERS.OPEN", "OPEN", 11, qualifier="SUPER")))
    expect(
        one(r, "CALLS", "W_ORDERS.OPEN", "OPEN"),
        "unresolved",
        "ancestor-not-in-project",
    )


def test_super_call_to_an_event_the_ancestor_lacks() -> None:
    r = run(orders(c("W_ORDERS.OPEN", "UE_NONE", 11, qualifier="SUPER")), SHEET)
    expect(one(r, "CALLS", "W_ORDERS.OPEN", "UE_NONE"), "unresolved", "not-in-ancestor")


def test_a_call_naming_an_ancestor_looks_from_that_ancestor_up() -> None:
    """`call u_dw::clicked` in a control that inherits from u_dw (#37)."""
    named = {"names_event": True, "qualifier": "U_DW"}
    r = run(orders(c("W_ORDERS.DW_1.CLICKED", "CLICKED", 46, **named)), SHEET, U_DW)
    expect(
        one(r, "CALLS", "W_ORDERS.DW_1.CLICKED", "CLICKED"),
        "exact",
        "super-call",
        "u_dw.sru::U_DW.CLICKED",
    )
    missing = c("W_ORDERS.DW_1.CLICKED", "UE_NONE", 47, **named)
    r = run(orders(missing), SHEET, U_DW)
    expect(
        one(r, "CALLS", "W_ORDERS.DW_1.CLICKED", "UE_NONE"),
        "unresolved",
        "not-in-ancestor",
    )


def test_own_function_is_exact() -> None:
    r = run(orders(c("W_ORDERS.OPEN", "OF_RESET", 12)), SHEET)
    expect(
        one(r, "CALLS", "W_ORDERS.OPEN", "OF_RESET"),
        "exact",
        "own-member",
        "w_orders.srw::W_ORDERS.OF_RESET",
    )


def test_inherited_function_is_exact() -> None:
    r = run(orders(c("W_ORDERS.OPEN", "OF_LOG", 12)), SHEET)
    expect(
        one(r, "CALLS", "W_ORDERS.OPEN", "OF_LOG"),
        "exact",
        "inherited-member",
        "w_sheet.srw::W_SHEET.OF_LOG",
    )


def test_function_redefined_in_a_descendant_is_heuristic() -> None:
    sheet_calls = pb_object(
        "w_sheet.srw",
        "W_SHEET",
        "WINDOW",
        [
            ("event", "W_SHEET.OPEN", 10, 12, ()),
            ("function", "W_SHEET.OF_SAVE", 20, 30, ()),
        ],
        (c("W_SHEET.OPEN", "OF_SAVE", 11),),
    )
    child = pb_object(
        "w_child.srw", "W_CHILD", "W_SHEET", [("function", "W_CHILD.OF_SAVE", 5, 9, ())]
    )
    r = run(sheet_calls, child)
    expect(
        one(r, "CALLS", "W_SHEET.OPEN", "OF_SAVE"),
        "heuristic",
        "overridden-in-descendant",
        "w_sheet.srw::W_SHEET.OF_SAVE",
    )


# ---------------------------------------------------------------------------
# Receivers
# ---------------------------------------------------------------------------


def test_parent_in_a_control_script_is_the_object() -> None:
    call = c("W_ORDERS.CB_OK.CLICKED", "OF_RESET", 66, qualifier="PARENT")
    r = run(orders(call), SHEET)
    expect(
        one(r, "CALLS", "W_ORDERS.CB_OK.CLICKED", "OF_RESET"),
        "exact",
        "own-member",
        "w_orders.srw::W_ORDERS.OF_RESET",
    )


def test_parent_in_an_objects_own_script_is_not_guessed() -> None:
    """In a window's script `parent` is the window's parent, which is unknown."""
    call = c("W_ORDERS.OPEN", "OF_RESET", 12, qualifier="PARENT")
    r = run(orders(call), SHEET)
    expect(
        one(r, "CALLS", "W_ORDERS.OPEN", "OF_RESET"),
        "unresolved",
        "receiver-type-unknown",
    )


def test_control_receiver_uses_the_controls_ancestor() -> None:
    call = c("W_ORDERS.OPEN", "OF_FILTER", 13, qualifier="DW_1")
    r = run(orders(call), SHEET, U_DW)
    expect(
        one(r, "CALLS", "W_ORDERS.OPEN", "OF_FILTER"),
        "exact",
        "inherited-member",
        "u_dw.sru::U_DW.OF_FILTER",
    )


def test_variable_receiver_is_not_guessed() -> None:
    call = c("W_ORDERS.OPEN", "OF_RESET", 13, qualifier="LNV_HELPER")
    r = run(orders(call), SHEET)
    expect(
        one(r, "CALLS", "W_ORDERS.OPEN", "OF_RESET"),
        "unresolved",
        "receiver-type-unknown",
    )


# ---------------------------------------------------------------------------
# Open, create, TriggerEvent, system functions
# ---------------------------------------------------------------------------


def test_open_resolves_the_window() -> None:
    detail = pb_object("w_detail.srw", "W_DETAIL", "WINDOW")
    r = run(orders(c("W_ORDERS.OPEN", "W_DETAIL", 13, scope="program")), detail)
    expect(
        one(r, "CALLS", "W_ORDERS.OPEN", "W_DETAIL"),
        "exact",
        "open-object",
        "w_detail.srw::W_DETAIL",
    )
    r = run(orders(c("W_ORDERS.OPEN", "W_GONE", 13, scope="program")))
    expect(
        one(r, "CALLS", "W_ORDERS.OPEN", "W_GONE"),
        "unresolved",
        "open-object-not-in-project",
    )


def test_create_resolves_the_object() -> None:
    nvo = pb_object("n_cst_audit.sru", "N_CST_AUDIT", "NONVISUALOBJECT")
    r = run(orders(c("W_ORDERS.OF_RESET", "N_CST_AUDIT", 17)), nvo)
    expect(
        one(r, "CALLS", "W_ORDERS.OF_RESET", "N_CST_AUDIT"),
        "exact",
        "create-object",
        "n_cst_audit.sru::N_CST_AUDIT",
    )


def test_trigger_event_by_name_is_heuristic() -> None:
    call = c("W_ORDERS.CB_OK.CLICKED", "UE_SAVE", 67, form="literal")
    r = run(orders(call))
    expect(
        one(r, "CALLS", "W_ORDERS.CB_OK.CLICKED", "UE_SAVE"),
        "heuristic",
        "event-by-name",
        "w_orders.srw::W_ORDERS.UE_SAVE",
    )


def test_system_function_is_not_in_the_project() -> None:
    r = run(orders(c("W_ORDERS.OPEN", "MESSAGEBOX", 14)))
    expect(
        one(r, "CALLS", "W_ORDERS.OPEN", "MESSAGEBOX"), "unresolved", "not-in-project"
    )


# ---------------------------------------------------------------------------
# End to end with the real parser
# ---------------------------------------------------------------------------


def _pb_built() -> bool:
    return grammars.is_built(find_languages().languages["powerbuilder"].grammar)


@pytest.mark.skipif(
    not _pb_built(), reason="run `legacy-alchemy grammars build powerbuilder`"
)
def test_fixture_resolves_end_to_end(tmp_path: Path) -> None:
    (tmp_path / "basic.srw").write_bytes(FIXTURE.read_bytes())
    r = resolve(parse_project(tmp_path))
    expect(
        one(r, "CALLS", "W_ORDERS.DW_ORDERS.CLICKED", "OF_SAVE"),
        "exact",
        "own-member",
        "basic.srw::W_ORDERS.OF_SAVE",
    )
    expect(
        one(r, "CALLS", "W_ORDERS.CB_SAVE.CLICKED", "UE_SAVE"),
        "unresolved",
        "not-in-project",
    )
    expect(
        one(r, "CALLS", "W_ORDERS.CREATE", "CB_SAVE"),
        "exact",
        "create-object",
        "basic.srw::W_ORDERS.CB_SAVE",
    )
    expect(
        one(r, "INHERITS", "W_ORDERS", "W_SHEET"),
        "unresolved",
        "ancestor-not-in-project",
    )
