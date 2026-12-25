"""PowerBuilder `on X.create` / `on X.destroy` blocks belong to X.

The block's position says nothing: an exported menu may list it after another
item's header, and a menu that inherits its items lists blocks for items it
never declares (examples/appexamp.pbl/m_sheetframe.srm:20, `on m_new.create`).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from legacy_alchemy.parsers.registry import get_parser

PARSER = get_parser("powerbuilder")
FIXTURE = (
    Path(__file__).parents[2]
    / "src"
    / "legacy_alchemy"
    / "languages"
    / "powerbuilder"
    / "fixtures"
    / "menu_owners.srm"
)

pytestmark = pytest.mark.skipif(
    PARSER is None or not getattr(PARSER, "available", False),
    reason="the powerscript grammar is not built",
)


def _parsed():  # type: ignore[no-untyped-def]
    assert PARSER is not None
    return PARSER.parse_file("menu_owners.srm", FIXTURE.read_text(encoding="utf-8"))


def test_each_block_belongs_to_the_item_it_names() -> None:
    units = {u.qualified_name: u for u in _parsed().entities}
    owners = {
        q: u.parent
        for q, u in units.items()
        if u.kind == "event" and u.name in ("CREATE", "DESTROY")
    }
    assert owners == {
        "M_DEMO.CREATE": "M_DEMO",
        "M_DEMO.DESTROY": "M_DEMO",
        "M_DEMO.M_FILE.CREATE": "M_DEMO.M_FILE",
        # written after m_open's header, still m_new's
        "M_DEMO.M_NEW.CREATE": "M_DEMO.M_NEW",
        "M_DEMO.M_OPEN.CREATE": "M_DEMO.M_OPEN",
        # m_inherited is not declared here: no owner is guessed
        "M_INHERITED.CREATE": "menu_owners.srm",
    }


def test_calls_inside_a_block_come_from_that_block() -> None:
    supers = {
        (c.caller, c.line)
        for c in _parsed().calls
        if c.qualifier == "SUPER" and c.callee_text == "CREATE"
    }
    assert supers == {
        ("M_DEMO.CREATE", 20),
        ("M_DEMO.M_FILE.CREATE", 33),
        ("M_DEMO.M_NEW.CREATE", 49),
        ("M_DEMO.M_OPEN.CREATE", 54),
        ("M_INHERITED.CREATE", 59),
    }


def test_an_undeclared_owner_is_reported_without_making_the_file_partial() -> None:
    pf = _parsed()
    assert [(d.line, d.severity) for d in pf.diagnostics] == [(58, "warning")]
    assert "M_INHERITED" in pf.diagnostics[0].message.upper()
    assert pf.status == "complete"
