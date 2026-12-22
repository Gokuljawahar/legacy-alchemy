"""Impact and paths must cross unit boundaries: callers name the program, but
the calls themselves are written in its paragraphs."""

from __future__ import annotations

from pathlib import Path

import pytest

from legacy_alchemy import grammars
from legacy_alchemy.services.indexing import index_project
from legacy_alchemy.services.query import QueryService
from legacy_alchemy.store import open_store

needs_cobol = pytest.mark.skipif(
    not grammars.is_built(grammars.catalog().grammars["cobol"]),
    reason="run `legacy-alchemy grammars build cobol`",
)


def _program(name: str, calls: str) -> str:
    return f"""\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. {name}.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       COPY MISSCPY.
       PROCEDURE DIVISION.
       MAIN-PARA.
           PERFORM WORK-PARA.
           STOP RUN.
       WORK-PARA.
           CALL '{calls}'.
"""


def _index(tmp_path: Path, files: dict[str, str]) -> QueryService:
    root = tmp_path / "src"
    root.mkdir()
    for name, text in files.items():
        (root / name).write_text(text, encoding="utf-8", newline="\n")
    store = open_store(tmp_path / "state.db")
    index_project(store, root)
    project = store.projects.get_by_root(str(root.resolve()))
    assert project is not None
    return QueryService(store, project.id, owns_store=True)


@pytest.fixture
def chain(tmp_path: Path) -> QueryService:
    """PROGA calls PROGB calls PROGC."""
    return _index(
        tmp_path,
        {
            "PROGA.cbl": _program("PROGA", "PROGB"),
            "PROGB.cbl": _program("PROGB", "PROGC"),
            "PROGC.cbl": _program("PROGC", "NOPROG"),
        },
    )


@needs_cobol
@pytest.mark.parametrize("changed", ["PROGC", "PROGC.WORK-PARA"])
def test_impact_reaches_indirect_calling_programs(
    chain: QueryService, changed: str
) -> None:
    with chain as q:
        found = q.impact(f"PROGC.cbl::{changed}")
    assert {"PROGA.cbl", "PROGB.cbl"} <= {u.path for u in found.certain}
    assert found.likely == ()


@needs_cobol
def test_impact_does_not_list_the_changed_unit_or_what_it_calls(
    chain: QueryService,
) -> None:
    with chain as q:
        found = q.impact("PROGB.cbl::PROGB")
    assert {u.path for u in found.certain} == {"PROGA.cbl"}


@needs_cobol
def test_path_crosses_from_a_program_to_its_paragraphs(chain: QueryService) -> None:
    with chain as q:
        steps = q.path("PROGA.cbl::PROGA", "PROGC.cbl::PROGC")
    assert steps is not None
    assert [u.qualified_name for u in steps] == [
        "PROGA",
        "PROGA.WORK-PARA",
        "PROGB",
        "PROGB.WORK-PARA",
        "PROGC",
    ]


@needs_cobol
def test_missing_copybooks_are_a_blind_spot(chain: QueryService) -> None:
    with chain as q:
        found = q.impact("PROGC.cbl::PROGC")
    assert "3 includes in the project are unresolved" in found.blind_spots


def test_changing_a_class_affects_callers_of_its_methods(tmp_path: Path) -> None:
    files = {
        "models.py": "class User:\n    @staticmethod\n    def save():\n        pass\n",
        "app.py": "from models import User\n\n\ndef run():\n    User.save()\n",
    }
    with _index(tmp_path, files) as q:
        found = q.impact("models.py::models.User")
        names = {u.qualified_name for u in (*found.certain, *found.likely)}
    assert names == {"app.run"}


def test_a_method_is_only_a_likely_effect_for_users_of_its_class(
    tmp_path: Path,
) -> None:
    """Creating an object does not prove that one of its methods runs."""
    files = {
        "models.py": "class User:\n    def save(self):\n        pass\n",
        "app.py": "from models import User\n\n\ndef make():\n    return User()\n",
    }
    with _index(tmp_path, files) as q:
        found = q.impact("models.py::models.User.save")
    assert "app.make" not in {u.qualified_name for u in found.certain}
    assert "app.make" in {u.qualified_name for u in found.likely}
