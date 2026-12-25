"""PowerBuilder support: language detection, decoding, SQL tables, parsing."""

from __future__ import annotations

import codecs
from pathlib import Path

import pytest
from click.testing import CliRunner

from legacy_alchemy import grammars
from legacy_alchemy.cli import main
from legacy_alchemy.core.model import ParsedFile
from legacy_alchemy.languages import find_languages
from legacy_alchemy.parsers.lookup import language_for
from legacy_alchemy.parsers.project import parse_project
from legacy_alchemy.parsers.query_driven import sql_tables
from legacy_alchemy.parsers.registry import get_parser
from legacy_alchemy.scanner import decode_source

WINDOW = """\
HA$PBExportHeader$w_orders.srw
$PBExportComments$Order entry
forward
global type w_orders from w_sheet
end type
type dw_orders from u_dw within w_orders
end type
end forward

global type w_orders from w_sheet
string title = "Orders"
dw_orders dw_orders
end type
global w_orders w_orders

forward prototypes
public function integer of_save ()
end prototypes

public function integer of_save ();long ll_count
SELECT count(*) INTO :ll_count FROM "orders" WHERE status = 'OPEN';
UPDATE order_audit SET saved = 1;
Return dw_orders.Update()
end function

event open;call super::open;dw_orders.DataObject = "d_orders"
Open(w_order_detail)
end event

type dw_orders from u_dw within w_orders
string DataObject = "d_orders_grid"
end type

event clicked;call super::clicked;parent.of_save()
end event
"""


def _pb_built() -> bool:
    return grammars.is_built(find_languages().languages["powerbuilder"].grammar)


# ---------------------------------------------------------------------------
# Detection and decoding (no grammar needed)
# ---------------------------------------------------------------------------


def test_language_comes_from_the_language_folders() -> None:
    assert language_for("w_main.srw") == "powerbuilder"
    assert language_for("n_cst_app.SRU") == "powerbuilder"
    assert language_for("d_orders.srd") == "datawindow"
    assert language_for("prog.cbl") == "cobol"
    assert language_for("tool.py") is None  # not a legacy language
    assert language_for("notes.txt") is None


def test_decode_utf16_export() -> None:
    data = codecs.BOM_UTF16_LE + "global type w_a from window".encode("utf-16-le")
    assert decode_source(data) == "global type w_a from window"
    assert decode_source("café".encode("cp1252")) == "café"


def test_project_picks_up_powerbuilder_files(tmp_path: Path) -> None:
    (tmp_path / "w_orders.srw").write_bytes(
        codecs.BOM_UTF16_LE + WINDOW.encode("utf-16-le")
    )
    (tmp_path / "d_orders.srd").write_text(
        "release 12;\n", encoding="utf-8", newline="\n"
    )
    langs = {f.path: f.language for f in parse_project(tmp_path).files}
    assert langs == {"w_orders.srw": "powerbuilder", "d_orders.srd": "datawindow"}


def test_sql_tables() -> None:
    assert sql_tables(' x INTO :v FROM "orders" o, dbo.items i', "read").tables == (
        ("orders", "read", 0),
        ("dbo.items", "read", 0),
    )
    assert sql_tables(" INTO audit (a) SELECT a FROM src", "write").tables == (
        ("audit", "write", 0),
        ("src", "read", 0),
    )
    assert sql_tables(" x\nFROM t WHERE n = 'FROM fake'", "read").tables == (
        ("t", "read", 1),
    )


def test_grammars_list_command() -> None:
    result = CliRunner().invoke(main, ["grammars", "list"])
    assert result.exit_code == 0
    assert "PowerBuilder" in result.output


# ---------------------------------------------------------------------------
# Parsing (needs `legacy-alchemy grammars build powerbuilder`)
# ---------------------------------------------------------------------------

needs_grammar = pytest.mark.skipif(
    not _pb_built(), reason="run `legacy-alchemy grammars build powerbuilder`"
)


def _parse_window() -> ParsedFile:
    parser = get_parser("powerbuilder")
    assert parser is not None
    return parser.parse_file("w_orders.srw", WINDOW)


@needs_grammar
def test_powerbuilder_structure() -> None:
    pf = _parse_window()
    assert pf.diagnostics == ()
    kinds = {u.qualified_name: u.kind for u in pf.entities if u.kind != "module"}
    assert kinds == {
        "W_ORDERS": "object",
        "W_ORDERS.OF_SAVE": "function",
        "W_ORDERS.OPEN": "event",
        "W_ORDERS.DW_ORDERS": "control",
        "W_ORDERS.DW_ORDERS.CLICKED": "event",
    }


@needs_grammar
def test_powerbuilder_references() -> None:
    """The old engine's facts in the new model: `SUPER.OPEN` is callee OPEN
    with qualifier SUPER, `inherit` is `Unit.bases`, data use is DataAccess."""
    pf = _parse_window()
    units = {u.qualified_name: u for u in pf.entities}
    assert units["W_ORDERS"].bases == ("W_SHEET",)
    calls = {(c.scope, c.qualifier, c.callee_text, c.caller) for c in pf.calls}
    assert ("any", "SUPER", "OPEN", "W_ORDERS.OPEN") in calls
    assert ("program", None, "W_ORDER_DETAIL", "W_ORDERS.OPEN") in calls
    assert ("any", "PARENT", "OF_SAVE", "W_ORDERS.DW_ORDERS.CLICKED") in calls
    data = {(a.store.kind, a.op, a.store.name, a.scope) for a in pf.data_accesses}
    assert ("datawindow", "access", "D_ORDERS", "W_ORDERS.OPEN") in data
    assert ("datawindow", "access", "D_ORDERS_GRID", "W_ORDERS.DW_ORDERS") in data
    assert ("table", "read", "ORDERS", "W_ORDERS.OF_SAVE") in data
    assert ("table", "update", "ORDER_AUDIT", "W_ORDERS.OF_SAVE") in data
