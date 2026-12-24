"""The v3 schema holds everything the resolver produces, losslessly.

The builder that writes resolver output for real is T8. This test only maps
`ResolvedProject` to the store's input records in the simplest way and checks
that every node, edge and dependency comes back unchanged: redefinition ids
(`#2`), candidates on unresolved edges, partial and unparsed files.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from legacy_alchemy.core.model import ParsedProject
from legacy_alchemy.graph.resolver import ResolvedProject, resolve
from legacy_alchemy.parsers.project import parse_project
from legacy_alchemy.store import Store, open_store
from legacy_alchemy.store.models import EdgeInput, EntityInput, FileInput
from tests.graph.test_resolver_powerbuilder import c, pb_object
from tests.graph.test_resolver_project import (
    PROJECT,
    _grammars_built,
    facts_project,
)
from tests.graph.test_resolver_rules import duplicate_names


def overrides() -> ParsedProject:
    """A PowerBuilder call to a function a descendant redefines: heuristic."""
    sheet = pb_object(
        "w_sheet.srw",
        "W_SHEET",
        "WINDOW",
        [
            ("event", "W_SHEET.OPEN", 10, 12, ()),
            ("function", "W_SHEET.OF_SAVE", 20, 30, ()),
        ],
        (c("W_SHEET.OPEN", "OF_SAVE", 11),),
    )
    child = pb_object(
        "w_child.srw", "W_CHILD", "W_SHEET", [("function", "W_CHILD.OF_SAVE", 5, 9, ())]
    )
    return ParsedProject(root=".", files=(sheet, child))


def projects() -> dict[str, ParsedProject]:
    found = {
        "facts": facts_project(),
        "duplicates": duplicate_names(),
        "overrides": overrides(),
    }
    if _grammars_built():
        found["resolver_project"] = parse_project(PROJECT)
    return found


def persist(store: Store, project: ParsedProject, r: ResolvedProject) -> int:
    pid = store.projects.create("t", project.root).id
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


@pytest.mark.parametrize(
    "name", ["facts", "duplicates", "overrides", "resolver_project"]
)
def test_resolver_output_round_trips_through_the_store(
    tmp_path: Path, name: str
) -> None:
    available = projects()
    if name not in available:
        pytest.skip("run `legacy-alchemy grammars build cobol powerbuilder`")
    project = available[name]
    r = resolve(project)
    with open_store(tmp_path / "state.db") as store:
        pid = persist(store, project, r)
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
    facts = resolve(facts_project())
    over = resolve(overrides())
    assert any(n.parse_status == "partial" for n in facts.nodes)
    assert any(n.parse_status == "unparsed" for n in facts.nodes)
    assert any(e.resolution == "heuristic" for e in over.edges)
    assert any(e.resolution == "unresolved" and e.candidates for e in facts.edges)
    dup = duplicate_names()
    r = resolve(dup)
    assert {"dup.cbl::D.WORK", "dup.cbl::D.WORK#2"} <= {n.node_id for n in r.nodes}
    with open_store(tmp_path / "state.db") as store:
        pid = persist(store, dup, r)
        assert store.entities.get_by_node_id(pid, "dup.cbl::D.WORK#2") is not None
