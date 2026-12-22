"""services/query.py: product reads come from SQLite (R3.1) with locations (R3.2)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from legacy_alchemy import grammars
from legacy_alchemy.cli import main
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
    return grammars.is_built(grammars.catalog().grammars["cobol"])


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


def test_every_read_but_cypher_works_without_relate(
    analysed_project: Path, runner: CliRunner
) -> None:
    """R3.1: delete the relate export; every committed output except the Cypher
    cases is unchanged, so none of them read it."""
    from tests.test_expected_output import CASES, normalise

    # The multi-agent lenses still run Cypher on relate; task 11 rebuilds that
    # export from SQLite on demand and removes this exclusion.
    lenses = {"cli_ask_max_roles", "cli_ask_multi_agent", "cli_ask_single_role"}
    names = sorted(n for n in CASES if "cypher" not in n and n not in lenses)
    before = {
        n: normalise(CASES[n](runner, analysed_project), analysed_project)
        for n in names
    }
    (analysed_project / ".legacy-alchemy" / "code.rl").unlink()
    after = {
        n: normalise(CASES[n](runner, analysed_project), analysed_project)
        for n in names
    }
    assert after == before
