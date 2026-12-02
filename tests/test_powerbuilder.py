"""PowerBuilder support: language detection, decoding, SQL tables, parsing."""

from __future__ import annotations

import codecs
from pathlib import Path

import pytest
from click.testing import CliRunner

from legacy_alchemy import grammars
from legacy_alchemy.cli import main
from legacy_alchemy.parsing import _sql_tables, parse
from legacy_alchemy.scanner import decode_source, detect_language, scan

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
    return grammars.is_built(grammars.catalog().grammars["powerscript"])


# ---------------------------------------------------------------------------
# Detection and decoding (no grammar needed)
# ---------------------------------------------------------------------------


def test_detect_language_from_catalog() -> None:
    assert detect_language(Path("w_main.srw"), "") == "powerbuilder"
    assert detect_language(Path("n_cst_app.SRU"), "") == "powerbuilder"
    assert detect_language(Path("d_orders.srd"), "") == "datawindow"
    assert detect_language(Path("prog.cbl"), "") == "cobol"
    assert detect_language(Path("tool.py"), "") == "python"
    assert detect_language(Path("notes.txt"), "") is None


def test_decode_utf16_export() -> None:
    data = codecs.BOM_UTF16_LE + "global type w_a from window".encode("utf-16-le")
    assert decode_source(data) == "global type w_a from window"
    assert decode_source("café".encode("cp1252")) == "café"


def test_scan_picks_up_powerbuilder_files(tmp_path: Path) -> None:
    (tmp_path / "w_orders.srw").write_bytes(
        codecs.BOM_UTF16_LE + WINDOW.encode("utf-16-le")
    )
    (tmp_path / "d_orders.srd").write_text("release 12;\n")
    langs = {n.relative_path: n.language for n in scan(tmp_path)}
    assert langs == {"w_orders.srw": "powerbuilder", "d_orders.srd": "datawindow"}


def test_sql_tables() -> None:
    assert _sql_tables(' x INTO :v FROM "orders" o, dbo.items i', "read") == [
        ("orders", "read", 0),
        ("dbo.items", "read", 0),
    ]
    assert _sql_tables(" INTO audit (a) SELECT a FROM src", "write") == [
        ("audit", "write", 0),
        ("src", "read", 0),
    ]
    assert _sql_tables(" x\nFROM t WHERE n = 'FROM fake'", "read") == [("t", "read", 1)]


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


@needs_grammar
def test_powerbuilder_structure() -> None:
    pf = parse("powerbuilder", WINDOW)
    assert pf.error == "" and pf.error_lines == 0
    assert pf.module_names == ["W_ORDERS"]
    kinds = {s.qualname: s.kind for s in pf.symbols}
    assert kinds == {
        "W_ORDERS": "object",
        "W_ORDERS.OF_SAVE": "function",
        "W_ORDERS.OPEN": "event",
        "W_ORDERS.DW_ORDERS": "control",
        "W_ORDERS.DW_ORDERS.CLICKED": "event",
    }


@needs_grammar
def test_powerbuilder_references() -> None:
    pf = parse("powerbuilder", WINDOW)
    refs = {
        (r.kind, r.scope if r.kind == "call" else r.data_kind, r.op, r.target, r.caller)
        for r in pf.references
    }
    assert any(
        r.kind == "inherit" and r.target == "W_SHEET" and r.caller == "W_ORDERS"
        for r in pf.references
    )
    assert ("call", "any", "", "SUPER.OPEN", "W_ORDERS.OPEN") in refs
    assert ("call", "program", "", "W_ORDER_DETAIL", "W_ORDERS.OPEN") in refs
    assert ("call", "any", "", "PARENT.OF_SAVE", "W_ORDERS.DW_ORDERS.CLICKED") in refs
    assert ("data", "datawindow", "access", "D_ORDERS", "W_ORDERS.OPEN") in refs
    grid = ("data", "datawindow", "access", "D_ORDERS_GRID", "W_ORDERS.DW_ORDERS")
    assert grid in refs
    assert ("data", "table", "read", "ORDERS", "W_ORDERS.OF_SAVE") in refs
    assert ("data", "table", "update", "ORDER_AUDIT", "W_ORDERS.OF_SAVE") in refs
