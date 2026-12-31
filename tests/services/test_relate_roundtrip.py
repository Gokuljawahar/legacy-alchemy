"""Relate persists every resolver fact losslessly."""

from __future__ import annotations

from pathlib import Path

import pytest

from legacy_alchemy.core.model import ParsedProject
from legacy_alchemy.cypher import relate_graph
from legacy_alchemy.graph.resolver import ResolvedProject, resolve
from legacy_alchemy.parsers.project import parse_project
from legacy_alchemy.parsers.registry import default_registry
from legacy_alchemy.services.indexing import _graph_data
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
        "w_child.srw",
        "W_CHILD",
        "W_SHEET",
        [("function", "W_CHILD.OF_SAVE", 5, 9, ())],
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


def persist(
    tmp_path: Path, project: ParsedProject, resolved: ResolvedProject
) -> relate_graph.GraphSnapshot:
    registry = default_registry()
    data = _graph_data(
        list(project.files),
        resolved,
        registry,
        {file.path: 0 for file in project.files},
        set(),
    )
    path = tmp_path / "code.rl"
    prepared = relate_graph.prepare(path, 1, data)
    prepared.install()
    return relate_graph.load(path)


@pytest.mark.parametrize(
    "name", ["facts", "duplicates", "overrides", "resolver_project"]
)
def test_resolver_output_round_trips_through_relate(tmp_path: Path, name: str) -> None:
    available = projects()
    if name not in available:
        pytest.skip("run `legacy-alchemy grammars build cobol powerbuilder`")
    project = available[name]
    resolved = resolve(project)
    snapshot = persist(tmp_path, project, resolved)
    entities = {entity.node_id: entity for entity in snapshot.entities}

    for node in resolved.nodes:
        row = entities[node.node_id]
        entity = node.entity
        assert (row.path, row.kind, row.name, row.qualified_name) == (
            node.path,
            entity.kind,
            entity.name,
            entity.qualified_name,
        )
        assert (row.start_line, row.end_line, row.signature, row.docstring) == (
            entity.span.start_line,
            entity.span.end_line,
            entity.signature,
            entity.docstring,
        )
        assert row.decorators == entity.decorators
        parent = entities.get(node.parent_id or "")
        assert row.parent_id == (parent.id if parent else None)

    stored = {
        (
            edge.kind,
            edge.src_node_id,
            edge.dst_node_id,
            edge.dst_ref,
            edge.line,
            edge.resolution,
            edge.reason,
            edge.candidates,
            (
                (
                    edge.dst_store.kind,
                    edge.dst_store.name,
                    edge.dst_store.qualifier,
                )
                if edge.dst_store is not None
                else None
            ),
            edge.op,
        )
        for edge in snapshot.edges
    }
    expected = {
        (
            edge.kind,
            edge.src_id,
            edge.dst_id,
            edge.dst_ref,
            edge.line,
            edge.resolution,
            edge.reason,
            edge.candidates,
            None,
            None,
        )
        for edge in resolved.edges
    }
    expected |= {
        (
            "ACCESSES",
            access.src_id,
            None,
            access.dst_ref,
            access.line,
            access.resolution,
            access.reason,
            access.candidates,
            (
                (access.store.kind, access.store.name, access.store.qualifier)
                if access.store is not None
                else None
            ),
            access.op,
        )
        for access in resolved.accesses
    }
    assert stored == expected
    assert len(snapshot.entities) == len(resolved.nodes)
    assert len(snapshot.edges) == len(resolved.edges) + len(resolved.accesses)
    partial = {file.path for file in snapshot.files if file.parse_status == "partial"}
    assert partial == {
        node.path for node in resolved.nodes if node.parse_status == "partial"
    }


def test_special_cases_are_present_in_the_fixtures(tmp_path: Path) -> None:
    facts = resolve(facts_project())
    over = resolve(overrides())
    assert any(node.parse_status == "partial" for node in facts.nodes)
    assert any(node.parse_status == "unparsed" for node in facts.nodes)
    assert any(edge.resolution == "heuristic" for edge in over.edges)
    assert any(
        edge.resolution == "unresolved" and edge.candidates for edge in facts.edges
    )
    duplicates = duplicate_names()
    resolved = resolve(duplicates)
    assert {"dup.cbl::D.WORK", "dup.cbl::D.WORK#2"} <= {
        node.node_id for node in resolved.nodes
    }
    snapshot = persist(tmp_path, duplicates, resolved)
    assert "dup.cbl::D.WORK#2" in {entity.node_id for entity in snapshot.entities}
