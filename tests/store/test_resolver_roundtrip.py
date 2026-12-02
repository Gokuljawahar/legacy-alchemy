"""The v3 schema holds everything the resolver produces, losslessly.

The builder that writes resolver output for real is T8. This test only maps
`ResolvedProject` to the store's input records in the simplest way and checks
that every node, edge and dependency comes back unchanged: redefinition ids
(`#2`), candidates on heuristic and unresolved edges, partial and unparsed files.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from legacy_alchemy.graph.resolver import ResolvedProject, resolve
from legacy_alchemy.parsers.project import parse_project
from legacy_alchemy.store import Store, open_store
from legacy_alchemy.store.models import EdgeInput, EntityInput, FileInput
from tests.graph.test_resolver_accuracy import METHODS, OVERRIDES, STARS, TWO_MAINS

FIXTURES = Path(__file__).parents[1] / "fixtures"


def persist(store: Store, root: Path, r: ResolvedProject) -> int:
    project = parse_project(root)
    pid = store.projects.create("t", str(root)).id
    status = {n.path: n.parse_status for n in r.nodes if n.kind == "module"}
    file_ids: dict[str, int] = {}
    for f in project.files:
        file_ids[f.path] = store.files.upsert(
            pid,
            FileInput(
                f.path,
                f.language,
                f.sha256,
                f.lines,
                parse_status=status[f.path],
                diagnostics=tuple(d.to_dict() for d in f.diagnostics),
            ),
        ).id
    by_file: dict[str, list[EntityInput]] = {}
    for n in r.nodes:
        e = n.entity
        by_file.setdefault(n.path, []).append(
            EntityInput(
                n.node_id,
                e.kind,
                e.name,
                e.qualified_name,
                e.span.start_line,
                e.span.end_line,
                n.parent_id,
                e.signature,
                e.docstring,
                e.decorators,
            )
        )
    for path, entities in by_file.items():
        store.entities.replace_for_file(pid, file_ids[path], entities)
    store.edges.replace_all(
        pid,
        [
            EdgeInput(
                e.kind,
                e.src_id,
                e.dst_id,
                e.dst_ref,
                e.line,
                e.resolution,
                e.reason,
                e.candidates,
            )
            for e in r.edges
        ],
    )
    return pid


def write(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    return root


@pytest.mark.parametrize(
    "name",
    [
        "resolver_project",
        "scanner_parity",
        "two_mains",
        "methods",
        "stars",
        "overrides",
    ],
)
def test_resolver_output_round_trips_through_the_store(
    tmp_path: Path, name: str
) -> None:
    trees = {
        "two_mains": TWO_MAINS,
        "methods": METHODS,
        "stars": STARS,
        "overrides": OVERRIDES,
    }
    root = (
        FIXTURES / name
        if name in ("resolver_project", "scanner_parity")
        else write(tmp_path / name, trees[name])
    )
    r = resolve(parse_project(root))
    with open_store(tmp_path / "state.db") as store:
        pid = persist(store, root, r)
    with open_store(tmp_path / "state.db") as store:
        for n in r.nodes:
            row = store.entities.get_by_node_id(pid, n.node_id)
            assert row is not None, n.node_id
            e = n.entity
            assert (row.path, row.kind, row.name, row.qualified_name) == (
                n.path,
                e.kind,
                e.name,
                e.qualified_name,
            )
            assert (row.start_line, row.end_line, row.signature, row.docstring) == (
                e.span.start_line,
                e.span.end_line,
                e.signature,
                e.docstring,
            )
            assert row.decorators == e.decorators
            parent = (
                store.entities.get_by_node_id(pid, n.parent_id) if n.parent_id else None
            )
            assert row.parent_id == (parent.id if parent else None)
        stored = set()
        for n in r.nodes:
            for e in store.edges.outgoing(pid, n.node_id):
                stored.add(
                    (
                        e.kind,
                        e.src_node_id,
                        e.dst_node_id,
                        e.dst_ref,
                        e.line,
                        e.resolution,
                        e.reason,
                        e.candidates,
                    )
                )
        expected = {
            (
                e.kind,
                e.src_id,
                e.dst_id,
                e.dst_ref,
                e.line,
                e.resolution,
                e.reason,
                e.candidates,
            )
            for e in r.edges
        }
        assert stored == expected
        assert store.entities.counts(pid).total == len(r.nodes)
        assert store.edges.counts(pid).total == len(r.edges)
        partial = {f.path for f in store.files.partial(pid)}
        assert partial == {n.path for n in r.nodes if n.parse_status == "partial"}


def test_special_cases_are_present_in_the_fixtures(tmp_path: Path) -> None:
    """Guards the round-trip test: it must actually cover these cases."""
    stars = resolve(parse_project(write(tmp_path / "s", STARS)))
    over = resolve(parse_project(write(tmp_path / "o", OVERRIDES)))
    parity = resolve(parse_project(FIXTURES / "scanner_parity"))
    assert any(n.parse_status == "partial" for n in stars.nodes)
    assert any(n.parse_status == "unparsed" for n in parity.nodes)
    assert any(e.resolution == "heuristic" and e.candidates for e in over.edges)
    assert any(e.resolution == "unresolved" and e.candidates for e in stars.edges)
    redefined = write(
        tmp_path / "r", {"r.py": "if x:\n    def f(): ...\nelse:\n    def f(): ...\n"}
    )
    r = resolve(parse_project(redefined))
    assert {"r.py::r.f", "r.py::r.f#2"} <= {n.node_id for n in r.nodes}
    with open_store(tmp_path / "state.db") as store:
        pid = persist(store, redefined, r)
        assert store.entities.get_by_node_id(pid, "r.py::r.f#2") is not None
