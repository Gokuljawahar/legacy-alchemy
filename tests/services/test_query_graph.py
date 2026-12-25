"""QueryService graph questions on a small COBOL project."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from legacy_alchemy import grammars
from legacy_alchemy.languages import find_languages
from legacy_alchemy.services.indexing import index_project
from legacy_alchemy.services.query import QueryService
from legacy_alchemy.store import open_store

pytestmark = pytest.mark.skipif(
    not grammars.is_built(find_languages().languages["cobol"].grammar),
    reason="run `legacy-alchemy grammars build cobol`",
)


def _program(name: str, body: str, storage: str = "") -> str:
    return (
        "       IDENTIFICATION DIVISION.\n"
        f"       PROGRAM-ID. {name}.\n"
        "       DATA DIVISION.\n"
        "       WORKING-STORAGE SECTION.\n"
        f"{storage}"
        "       PROCEDURE DIVISION.\n"
        "       MAIN-PARA.\n"
        f"{body}"
        "           GOBACK.\n"
    )


def _calls(*names: str) -> str:
    return "".join(f"           CALL '{n}'\n" for n in names)


FILES = {
    "A.cbl": _program("A", _calls("B")),
    "B.cbl": _program("B", _calls("C")),
    "C.cbl": _program("C", ""),
    # CALL WS-PGM: one VALUE and never written, so the edge is a heuristic
    "D.cbl": _program(
        "D",
        "           CALL WS-PGM\n           PERFORM K-PARA\n"
        "           GOBACK.\n       K-PARA.\n           CALL 'NOWHERE'\n",
        "       01  WS-PGM PIC X(8) VALUE 'E'.\n",
    ),
    "E.cbl": _program("E", ""),
    # a call cycle, and a program that depends on it
    "P.cbl": _program("P", _calls("Q")),
    "Q.cbl": _program("Q", _calls("P")),
    "R.cbl": _program("R", _calls("P")),
}


@pytest.fixture
def q(tmp_path: Path) -> Iterator[QueryService]:
    root = tmp_path / "src"
    root.mkdir()
    for rel, text in FILES.items():
        (root / rel).write_text(text, encoding="utf-8", newline="\n")
    store = open_store(tmp_path / "state.db", backup=False)
    pid = index_project(store, root).project_id
    service = QueryService(store, pid)
    yield service
    service.close()
    store.close()


def test_find_units_returns_locations(q: QueryService) -> None:
    (c,) = q.find_units("C", kinds=("program",))
    assert (c.node_id, c.location) == ("C.cbl::C", "C.cbl:1-7")


def test_callees_include_unresolved_calls_with_what_was_written(
    q: QueryService,
) -> None:
    out = q.callees("D.cbl::D.K-PARA")
    assert [(c.unit, c.ref, c.resolution) for c in out] == [
        (None, "NOWHERE", "unresolved")
    ]


def test_impact_separates_certain_from_likely(q: QueryService) -> None:
    chain = q.impact("C.cbl::C")
    assert {u.path for u in chain.certain} == {"A.cbl", "B.cbl"}
    assert chain.likely == ()
    via_heuristic = q.impact("E.cbl::E")
    assert via_heuristic.certain == ()
    assert {u.path for u in via_heuristic.likely} == {"D.cbl"}
    assert any("unresolved" in b for b in via_heuristic.blind_spots)


def test_path_follows_calls_one_way(q: QueryService) -> None:
    path = q.path("A.cbl::A", "C.cbl::C")
    assert [u.qualified_name for u in path or []] == [
        "A",
        "A.MAIN-PARA",
        "B",
        "B.MAIN-PARA",
        "C",
    ]
    assert q.path("C.cbl::C", "A.cbl::A") is None


def test_dependency_order_puts_dependencies_first_and_a_cycle_together(
    q: QueryService,
) -> None:
    assert q.dependency_order(["R.cbl", "Q.cbl", "P.cbl"]) == [
        "P.cbl",
        "Q.cbl",
        "R.cbl",
    ]
    assert q.dependency_order(["A.cbl", "B.cbl", "C.cbl"]) == [
        "C.cbl",
        "B.cbl",
        "A.cbl",
    ]


def test_file_level_questions_use_the_dependency_graph(q: QueryService) -> None:
    assert q.dependencies_of("A.cbl") == ["B.cbl"]
    assert q.dependents_of("P.cbl") == ["Q.cbl", "R.cbl"]
    assert ["P.cbl", "Q.cbl", "R.cbl"] in q.connected_components()
