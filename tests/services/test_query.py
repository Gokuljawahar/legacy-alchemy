"""services/query.py: product reads come from SQLite (R3.1) with locations (R3.2)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from legacy_alchemy import grammars
from legacy_alchemy.cli import main
from legacy_alchemy.languages import find_languages
from legacy_alchemy.services.query import open_query

PROGRAM_A = """\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. PAYMAIN.
       PROCEDURE DIVISION.
       0000-MAIN.
           PERFORM 1000-PAY
           GOBACK.
       1000-PAY.
           CALL 'PAYCALC'
           EXIT.
"""

PROGRAM_B = """\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. PAYCALC.
       PROCEDURE DIVISION.
       0000-CALC.
           GOBACK.
"""


def _cobol_built() -> bool:
    return grammars.is_built(find_languages().languages["cobol"].grammar)


@pytest.fixture
def cobol_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    src = tmp_path / "src"
    src.mkdir()
    for name, text in {"PAYMAIN.cbl": PROGRAM_A, "PAYCALC.cbl": PROGRAM_B}.items():
        (src / name).write_text(text, encoding="utf-8", newline="\n")
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    assert runner.invoke(main, ["init", "--name", "pay"]).exit_code == 0
    result = runner.invoke(main, ["analyze", "src"])
    assert result.exit_code == 0, result.output
    return tmp_path


@pytest.mark.skipif(
    not _cobol_built(), reason="run `legacy-alchemy grammars build cobol`"
)
def test_callers_of_the_second_program_include_the_first_with_its_line(
    cobol_project: Path,
) -> None:
    with open_query(cobol_project / ".legacy-alchemy") as q:
        (target,) = q.find_units("PAYCALC", kinds=("program",))
        callers = q.callers(target.node_id)
    assert [(c.unit.node_id, c.line, c.resolution) for c in callers] == [
        ("PAYMAIN.cbl::PAYMAIN.1000-PAY", 8, "exact")
    ]
    assert callers[0].unit.location == "PAYMAIN.cbl:7-9"


@pytest.mark.skipif(
    not _cobol_built(), reason="run `legacy-alchemy grammars build cobol`"
)
def test_the_cobol_caller_reaches_agents_through_mcp(cobol_project: Path) -> None:
    from legacy_alchemy import mcp_server as m

    symbols = json.loads(m.la_graph_symbols(str(cobol_project), "PAYCALC.cbl"))
    (program,) = [s for s in symbols["symbols"] if s["kind"] == "program"]
    assert program["called_by"] == [
        {
            "path": "PAYMAIN.cbl",
            "qualname": "PAYMAIN.1000-PAY",
            "lines": [8],
            "resolution": "exact",
        }
    ]
    used_by = json.loads(m.la_graph_query(str(cobol_project), "PAYCALC.cbl"))
    assert used_by["used_by"] == ["PAYMAIN.cbl"]


def test_code_reads_fail_closed_without_the_relate_graph(
    analysed_project: Path, runner: CliRunner
) -> None:
    """SQLite workflow history never substitutes for missing code context."""
    del runner  # fixture keeps this test aligned with the other CLI cases
    from legacy_alchemy import mcp_server as m

    graph = analysed_project / ".legacy-alchemy" / "code.rl"
    graph.unlink()
    outputs = (
        m.la_graph_stats(str(analysed_project)),
        m.la_graph_query(str(analysed_project), "service.tl"),
        m.la_graph_cypher(str(analysed_project), "MATCH (f:File) RETURN count(f) AS n"),
    )
    assert all("error" in json.loads(output) for output in outputs)
    assert not graph.exists(), "a read must not reconstruct Relate from SQLite"
