"""QueryService graph questions on a Python sample (no grammar needed)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from legacy_alchemy.services.indexing import index_project
from legacy_alchemy.services.query import QueryService
from legacy_alchemy.store import open_store

FILES = {
    "a.py": "from b import f\n\ndef top():\n    return f()\n",
    "b.py": "from c import g\n\ndef f():\n    return g()\n",
    "c.py": "def g():\n    return 1\n",
    # obj.save(): `save` exists once in the project, so the edge is a heuristic
    "d.py": "def h(obj):\n    return obj.save()\n\ndef k():\n    return nowhere()\n",
    "e.py": "class K:\n    def save(self):\n        return 2\n",
    # an import cycle, and a file that depends on it
    "p.py": "import q\n\ndef pp():\n    return 1\n",
    "q.py": "import p\n\ndef qq():\n    return 2\n",
    "r.py": "import p\n\ndef rr():\n    return p.pp()\n",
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
    (g,) = q.find_units("g", kinds=("function",))
    assert (g.node_id, g.location) == ("c.py::c.g", "c.py:1-2")


def test_callees_include_unresolved_calls_with_what_was_written(
    q: QueryService,
) -> None:
    out = q.callees("d.py::d.k")
    assert [(c.unit, c.ref, c.resolution) for c in out] == [
        (None, "nowhere", "unresolved")
    ]


def test_impact_separates_certain_from_likely(q: QueryService) -> None:
    chain = q.impact("c.py::c.g")
    assert [u.node_id for u in chain.certain] == ["a.py::a.top", "b.py::b.f"]
    assert chain.likely == ()
    via_heuristic = q.impact("e.py::e.K.save")
    assert via_heuristic.certain == ()
    assert [u.node_id for u in via_heuristic.likely] == ["d.py::d.h"]
    assert any("unresolved" in b for b in via_heuristic.blind_spots)


def test_path_follows_calls_one_way(q: QueryService) -> None:
    path = q.path("a.py::a.top", "c.py::c.g")
    assert [u.node_id for u in path or []] == [
        "a.py::a.top",
        "b.py::b.f",
        "c.py::c.g",
    ]
    assert q.path("c.py::c.g", "a.py::a.top") is None


def test_dependency_order_puts_dependencies_first_and_a_cycle_together(
    q: QueryService,
) -> None:
    assert q.dependency_order(["r.py", "q.py", "p.py"]) == ["p.py", "q.py", "r.py"]
    assert q.dependency_order(["a.py", "b.py", "c.py"]) == ["c.py", "b.py", "a.py"]


def test_file_level_questions_use_the_dependency_graph(q: QueryService) -> None:
    assert q.dependencies_of("a.py") == ["b.py"]
    assert q.dependents_of("p.py") == ["q.py", "r.py"]
    assert q.import_chain("a.py", "c.py") == ["a.py", "b.py", "c.py"]
    assert ["p.py", "q.py", "r.py"] in q.connected_components()
