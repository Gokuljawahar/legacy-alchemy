"""core/model.py: one model for every language, lossless JSON round trips."""

from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

from legacy_alchemy.core import model as m
from legacy_alchemy.parsers import base

CORE = Path(m.__file__).parent
FIXTURES = Path(__file__).parents[1] / "parsers" / "fixtures"
LANGUAGES = Path(__file__).parents[2] / "src" / "legacy_alchemy" / "languages"


def roundtrip(pf: m.ParsedFile) -> m.ParsedFile:
    return m.ParsedFile.from_dict(json.loads(json.dumps(pf.to_dict())))


# ---------------------------------------------------------------------------
# The cases prompt 2 names, written as a parser would emit them
# ---------------------------------------------------------------------------

COBOL = m.ParsedFile(
    path="app/CBACT01C.cbl",
    language="cobol",
    lines=120,
    entities=(
        m.Unit(
            "program",
            "CBACT01C",
            "CBACT01C",
            m.Span("app/CBACT01C.cbl", 1, 120),
            None,
        ),
        m.Unit(
            "paragraph",
            "1000-READ-ACCOUNT",
            "CBACT01C.1000-READ-ACCOUNT",
            m.Span("app/CBACT01C.cbl", 60, 75),
            "CBACT01C",
            spelling="1000-Read-Account",
        ),
    ),
    calls=(
        m.CallSite("CBACT01C", "1000-READ-ACCOUNT", 40, scope="local"),
        m.CallSite("CBACT01C", "CBACT02C", 41, scope="program", form="literal"),
        m.CallSite("CBACT01C", "WS-PGM", 42, scope="program", form="variable"),
    ),
    includes=(m.Include("CBACT01C", "CVACT01Y", 20),),
    data_accesses=(
        m.DataAccess(
            "CBACT01C.1000-READ-ACCOUNT",
            m.DataStore("table", "ACCOUNT", qualifier="PROD"),
            "read",
            64,
        ),
        m.DataAccess(
            "CBACT01C.1000-READ-ACCOUNT",
            m.DataStore("file", "ACCTDAT"),
            "read",
            70,
            form="literal",
        ),
    ),
    bindings=(
        m.ValueBinding("CBACT01C", "WS-PGM", "CBACT03C", 30, initial=True),
        m.ValueBinding("CBACT01C.1000-READ-ACCOUNT", "WS-PGM", None, 66, False),
    ),
)

POWERBUILDER = m.ParsedFile(
    path="w_orders.srw",
    language="powerbuilder",
    lines=80,
    entities=(
        m.Unit(
            "object",
            "w_orders",
            "w_orders",
            m.Span("w_orders.srw", 1, 80),
            None,
            bases=("w_sheet",),
        ),
        m.Unit(
            "control",
            "cb_ok",
            "w_orders.cb_ok",
            m.Span("w_orders.srw", 50, 70),
            "w_orders",
            bases=("commandbutton",),
        ),
        m.Unit(
            "event",
            "clicked",
            "w_orders.cb_ok.clicked",
            m.Span("w_orders.srw", 60, 68),
            "w_orders.cb_ok",
        ),
    ),
    calls=(
        m.CallSite("w_orders.cb_ok.clicked", "w_detail", 61, scope="program"),
        m.CallSite("w_orders.cb_ok.clicked", "ue_save", 62, form="literal"),
        m.CallSite("w_orders.cb_ok.clicked", "clicked", 63, qualifier="super"),
    ),
    data_accesses=(
        m.DataAccess(
            "w_orders.cb_ok",
            m.DataStore("datawindow", "d_orders"),
            "access",
            55,
            form="literal",
        ),
    ),
)


def test_cobol_paragraph_copy_and_sql_read_need_no_special_case() -> None:
    para = COBOL.entities[1]
    assert para.kind == "paragraph" and para.parent == "CBACT01C"
    assert COBOL.includes[0].target == "CVACT01Y"
    sql = COBOL.data_accesses[0]
    assert (sql.store.kind, sql.store.name, sql.op) == ("table", "ACCOUNT", "read")
    assert roundtrip(COBOL) == COBOL


def test_powerbuilder_control_event_needs_no_special_case() -> None:
    event = POWERBUILDER.entities[2]
    assert event.kind == "event" and event.parent == "w_orders.cb_ok"
    assert POWERBUILDER.entities[0].bases == ("w_sheet",)
    assert roundtrip(POWERBUILDER) == POWERBUILDER


def test_unit_kinds_are_open() -> None:
    unit = m.Unit("jcl-step", "STEP01", "JOB1.STEP01", m.Span("a.jcl", 3, 9), "JOB1")
    assert m.Unit.from_dict(unit.to_dict()) == unit
    assert "jcl-step" not in m.KNOWN_UNIT_KINDS


# ---------------------------------------------------------------------------
# Compatibility with parsers/base.py and stored JSON
# ---------------------------------------------------------------------------


def test_parsers_base_reexports_the_core_types() -> None:
    assert base.ParsedFile is m.ParsedFile
    assert base.Entity is m.Unit
    assert base.CallSite is m.CallSite
    assert base.DYNAMIC_CALLEE == m.DYNAMIC_CALLEE


def test_new_fields_at_their_default_are_not_serialised() -> None:
    pf = m.ParsedFile(
        path="a.py",
        language="python",
        lines=2,
        entities=(m.Unit("module", "a", "a", m.Span("a.py", 1, 2), None),),
        calls=(m.CallSite("a", "helper", 2),),
        diagnostics=(m.Diagnostic("a.py", 1, "bad"),),
    )
    d = pf.to_dict()
    assert set(d) == {
        "path",
        "language",
        "lines",
        "sha256",
        "entities",
        "imports",
        "calls",
        "diagnostics",
    }
    assert set(d["entities"][0]) == {
        "kind",
        "name",
        "qualified_name",
        "span",
        "parent",
        "signature",
        "docstring",
        "decorators",
        "bases",
    }
    assert d["calls"][0] == {"caller": "a", "callee_text": "helper", "line": 2}
    assert d["diagnostics"][0] == {"path": "a.py", "line": 1, "message": "bad"}


def test_committed_expected_files_load_and_reserialise_identically() -> None:
    files = sorted(FIXTURES.rglob("*.expected.json")) + sorted(
        LANGUAGES.glob("*/fixtures/*.expected.json")
    )
    assert files
    for path in files:
        data = json.loads(path.read_text(encoding="utf-8"))
        assert m.ParsedFile.from_dict(data).to_dict() == data, path.name


def test_every_fact_type_round_trips_with_non_default_values() -> None:
    full = m.ParsedFile(
        path="x.cbl",
        language="cobol",
        lines=5,
        sha256="ab" * 32,
        entities=COBOL.entities,
        imports=(m.ImportRef("x.py", "a.b", ("c",), (("c", "d"),), 1, 3, "x", True),),
        calls=(m.CallSite("x", "y", 1, "program", "dynamic", "q"),),
        diagnostics=(m.Diagnostic("x.cbl", None, "note", severity="warning"),),
        includes=(m.Include("x", "'MEMBER'", 2, form="literal"),),
        data_accesses=COBOL.data_accesses,
        bindings=COBOL.bindings,
    )
    assert roundtrip(full) == full


def test_project_round_trips() -> None:
    project = m.ParsedProject(
        root=".",
        files=(COBOL, POWERBUILDER),
        unparsed_languages=("java",),
        parser_versions={"cobol": "1", "powerbuilder": "1"},
    )
    loaded = m.ParsedProject.from_dict(json.loads(json.dumps(project.to_dict())))
    assert loaded == project


# ---------------------------------------------------------------------------
# Status (R2.3)
# ---------------------------------------------------------------------------


def test_an_error_diagnostic_makes_the_file_partial() -> None:
    clean = m.ParsedFile("a.cbl", "cobol", 1)
    warned = m.ParsedFile(
        "a.cbl", "cobol", 1, diagnostics=(m.Diagnostic("a.cbl", 1, "w", "warning"),)
    )
    broken = m.ParsedFile(
        "a.cbl", "cobol", 1, diagnostics=(m.Diagnostic("a.cbl", 1, "e"),)
    )
    assert (clean.status, warned.status, broken.status) == (
        "complete",
        "complete",
        "partial",
    )


# ---------------------------------------------------------------------------
# Dependency rule: core imports only the standard library
# ---------------------------------------------------------------------------


def test_core_imports_only_the_standard_library() -> None:
    offenders: list[str] = []
    for path in sorted(CORE.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            for name in names:
                top = name.split(".")[0]
                if top != "__future__" and top not in sys.stdlib_module_names:
                    offenders.append(f"{path.name}: {name}")
    assert offenders == []
