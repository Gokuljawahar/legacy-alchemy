"""What did we miss: the parts of a module that no rule cites."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from legacy_alchemy import grammars
from legacy_alchemy.languages import find_languages
from legacy_alchemy.services.coverage import coverage, uncited
from legacy_alchemy.services.indexing import index_project
from legacy_alchemy.services.query import CodePart, QueryService, open_query
from legacy_alchemy.services.specs import SpecViews, open_specs
from legacy_alchemy.store import open_store
from legacy_alchemy.workflow.run import run_specs
from tests.workflow.helpers import agents, make_project, options, payload

FIXTURES = Path("src/legacy_alchemy/languages")
THREE = "def one\n# 1\ndef two\ncall three\ndef three\n# 3\n"

Graph = Callable[[str, str], QueryService]


@pytest.fixture
def graph(tmp_path: Path) -> Iterator[Graph]:
    opened = []

    def index(language: str, name: str) -> QueryService:
        spec = find_languages().languages[language]
        if spec.grammar and not grammars.is_built(spec.grammar):
            pytest.skip(f"run `legacy-alchemy grammars build {language}`")
        (tmp_path / "src").mkdir()
        text = (FIXTURES / language / "fixtures" / name).read_bytes()
        (tmp_path / "src" / name).write_bytes(text)
        store = open_store(tmp_path / "s.db")
        done = index_project(store, tmp_path / "src", project_root=tmp_path)
        opened.append(QueryService(store, done.project_id, owns_store=True))
        return opened[-1]

    yield index
    for q in opened:
        q.close()


def _cites(module: str, *ranges: tuple[int, int]) -> list[dict[str, Any]]:
    return [{"path": module, "start_line": a, "end_line": b} for a, b in ranges]


def test_cobol_paragraphs_no_rule_cites(graph: Graph) -> None:
    q = graph("cobol", "basic.cbl")
    total, missed = uncited(q, "basic.cbl", _cites("basic.cbl", (23, 24)))
    names = [p.name.rpartition(".")[2] for p in missed]
    # the declared file and the sections around the paragraphs are not parts
    assert total == 5
    # the first two write: SQL INSERT, UPDATE and DELETE, and a CICS queue
    assert names == ["2000-READ-ACCOUNT", "3000-READ", "1000-OPEN-FILES", "2000-EXIT"]
    read = next(p for p in missed if p.name.endswith("3000-READ"))
    assert read.location == "basic.cbl:50-60" and any("ACCT" in d for d in read.does)


NO_PARAGRAPHS = """\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. PRINTALL.
       ENVIRONMENT DIVISION.
       INPUT-OUTPUT SECTION.
       FILE-CONTROL.
           SELECT ACCT-FILE ASSIGN TO ACCTFILE.
       PROCEDURE DIVISION.
           DISPLAY 'START'.
           GOBACK.
"""


def test_a_program_without_paragraphs_is_one_part(graph: Graph, tmp_path: Path) -> None:
    q = graph("cobol", "basic.cbl")
    (tmp_path / "src" / "print.cbl").write_text(NO_PARAGRAPHS, encoding="utf-8")
    index_project(q.store, tmp_path / "src", project_root=tmp_path)
    again = QueryService(q.store, q.project_id)
    assert again.partial_files() == {}
    assert [p.name for p in again.code_parts("print.cbl")] == ["PRINTALL"]


WRITES_LAST = """\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. FEES.
       PROCEDURE DIVISION.
       A-LONG.
           PERFORM C-LOG.
           PERFORM C-LOG.
           PERFORM B-SAVE.
       C-LOG.
           DISPLAY 'LOG'.
       B-SAVE.
           EXEC SQL UPDATE ACCOUNT SET FEE = 1 END-EXEC.
"""


def test_what_is_known_to_write_data_comes_first(graph: Graph, tmp_path: Path) -> None:
    q = graph("cobol", "basic.cbl")
    (tmp_path / "src" / "fees.cbl").write_text(WRITES_LAST, encoding="utf-8")
    index_project(q.store, tmp_path / "src", project_root=tmp_path)
    missed = uncited(QueryService(q.store, q.project_id), "fees.cbl", [])[1]
    assert [p.name for p in missed] == ["FEES.B-SAVE", "FEES.A-LONG", "FEES.C-LOG"]


def test_scattered_lines_are_shown_as_ranges() -> None:
    part = CodePart("A", "a.cbl", 3, 9, (), only=(3, 4, 5, 7, 9))
    assert part.location == "a.cbl:3-5,7,9"


def test_powerbuilder_events_and_functions(graph: Graph) -> None:
    q = graph("powerbuilder", "basic.srw")
    total, missed = uncited(q, "basic.srw", _cites("basic.srw", (24, 33)))
    assert total == 6, "controls and the window hold code, they are not parts"
    assert "W_ORDERS.OF_SAVE" not in {p.name for p in missed}
    assert "W_ORDERS.CB_SAVE.CLICKED" in {p.name for p in missed}


def test_code_outside_every_paragraph_is_a_part_too(tmp_path: Path) -> None:
    legacy = make_project(tmp_path, {"a.tl": "call x\ndef x\n# 1\n"})
    with open_query(legacy) as q:
        total, missed = uncited(q, "a.tl", [])
        assert total == 2
        assert ("a.tl:1", ("calls x",)) in {(p.location, p.does) for p in missed}
        beside = uncited(q, "a.tl", _cites("a.tl", (2, 3)))[1]
        assert [p.location for p in beside] == ["a.tl:1"]
        assert uncited(q, "a.tl", _cites("a.tl", (1, 3)))[1] == []


def test_a_citation_of_another_file_covers_nothing_here(tmp_path: Path) -> None:
    legacy = make_project(tmp_path, {"a.tl": "def a\n# 1\n", "b.tl": "def b\n"})
    with open_query(legacy) as q:
        assert len(uncited(q, "a.tl", _cites("b.tl", (1, 2)))[1]) == 1


def _views(root: Path, files: dict[str, str], respond: Any = None) -> Path:
    legacy = make_project(root, files)
    opts, _ = options(legacy, respond or agents())
    run_specs(opts)
    return legacy


def _of(views: SpecViews, module: str) -> Any:
    return next(c for c in coverage(views) if c.module_path == module)


def test_coverage_of_a_project(tmp_path: Path) -> None:
    legacy = _views(tmp_path, {"a.tl": THREE, "b.tl": "def b\n"})
    with open_specs(legacy) as views:
        a, b = _of(views, "a.tl"), _of(views, "b.tl")
    assert (a.state, a.parts) == ("checked", 3)
    assert [p.name for p in a.uncited] == ["a.two", "a.three"]
    assert b.uncited == ()


def test_a_changed_source_is_not_measured_with_old_line_numbers(
    tmp_path: Path,
) -> None:
    legacy = _views(tmp_path, {"a.tl": THREE})
    (tmp_path / "src" / "a.tl").write_text("def new\n" + THREE, encoding="utf-8")
    with open_store(legacy / "state.db", backup=False) as store:
        index_project(store, tmp_path / "src", project_root=tmp_path)
    with open_specs(legacy) as views:
        a = _of(views, "a.tl")
    assert (a.state, a.uncited) == ("outdated", ())


def test_no_spec_and_unreadable_code_are_said(tmp_path: Path) -> None:
    legacy = make_project(tmp_path, {"a.tl": "def a\n! broken\n"})
    with open_specs(legacy) as views:
        a = _of(views, "a.tl")
    assert a.state == "no spec" and a.parts == 1 and "line" in a.unread


def test_a_file_without_any_unit_is_never_left_out(tmp_path: Path) -> None:
    files = {"a.tl": "def a\n", "bad.tl": "! broken\n", "odd.tl": "# no unit\n"}
    legacy = _views(tmp_path, files)
    with open_specs(legacy) as views:
        bad, odd = _of(views, "bad.tl"), _of(views, "odd.tl")
        assert [c.module_path for c in coverage(views)] == ["a.tl", "bad.tl", "odd.tl"]
    assert (bad.state, odd.state) == ("unknown", "unknown")
    assert "line" in bad.unread and "no program units" in odd.unread


def test_the_reviewer_is_told_what_no_rule_cites(tmp_path: Path) -> None:
    seen: list[Any] = []

    def reviewer(_module: str, request: Any) -> None:
        seen.append(payload(request)["not_cited"])
        assert "`not_cited`" in request.prompt

    _views(tmp_path, {"a.tl": THREE}, agents(reviewer=reviewer))
    assert seen == [
        [
            {"name": "a.two", "location": "a.tl:3-4", "does": ["calls three"]},
            {"name": "a.three", "location": "a.tl:5-7", "does": []},
        ]
    ]


def test_an_older_run_without_the_list_can_still_be_reviewed(tmp_path: Path) -> None:
    from legacy_alchemy.contracts.specs import ReviewerInput

    assert "not_cited" not in ReviewerInput.model_json_schema()["required"]
