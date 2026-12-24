"""Resolver rules that hold for every language, checked on COBOL facts.

These came from the Python accuracy tests (removed with Python in prompt 02b).
The language-specific rules (PERFORM, CALL, COPY, PowerBuilder ancestors and
events) live in the per-language resolver tests.
"""

from __future__ import annotations

import pytest

from legacy_alchemy.core.model import ParsedFile, ParsedProject, Span, Unit
from legacy_alchemy.graph.resolver import Edge, node_id_for, resolve

from .helpers import expect, one
from .test_resolver_cobol import MAIN, perform, program, run


def test_one_name_in_two_programs_gives_two_node_ids() -> None:
    r = run(
        program("a.cbl", "A", [("paragraph", "A.MAIN", 5, 9)]),
        program("b.cbl", "B", [("paragraph", "B.MAIN", 5, 9)]),
    )
    ids = [n.node_id for n in r.nodes if n.entity.name == "MAIN"]
    assert ids == ["a.cbl::A.MAIN", "b.cbl::B.MAIN"]
    assert node_id_for("a.cbl", "A.MAIN") == "a.cbl::A.MAIN"


def test_a_partial_file_keeps_its_nodes_marked_partial() -> None:
    r = run(program("a.cbl", "A", MAIN, partial=True), program("b.cbl", "B"))
    assert {n.parse_status for n in r.nodes if n.path == "a.cbl"} == {"partial"}
    assert r.diagnostics["a.cbl"][0].message == "syntax error"
    assert {n.parse_status for n in r.nodes if n.path == "b.cbl"} == {"parsed"}


def test_a_file_without_a_parser_gets_a_module_node_and_no_edges() -> None:
    jcl = ParsedFile(path="jobs/run.jcl", language="jcl", lines=4)
    r = run(program("a.cbl", "A"), jcl)
    node = r.node("jobs/run.jcl::jobs.run")
    assert node.kind == "module" and node.parse_status == "unparsed"
    assert [e for e in r.edges if e.src_id.startswith("jobs/run.jcl")] == []


def duplicate_names() -> ParsedProject:
    """Two paragraphs with one qualified name, each with a call inside."""
    path = "dup.cbl"
    f = ParsedFile(
        path=path,
        language="cobol",
        lines=40,
        entities=(
            Unit("module", "dup", path, Span(path, 1, 40), None),
            Unit("program", "D", "D", Span(path, 1, 40), path),
            Unit("paragraph", "WORK", "D.WORK", Span(path, 5, 10), "D"),
            Unit("paragraph", "WORK", "D.WORK", Span(path, 11, 20), "D"),
            Unit("paragraph", "ONE", "D.ONE", Span(path, 21, 30), "D"),
            Unit("paragraph", "TWO", "D.TWO", Span(path, 31, 40), "D"),
        ),
        calls=(perform("D.WORK", "ONE", 6), perform("D.WORK", "TWO", 12)),
    )
    return ParsedProject(root=".", files=(f,))


def test_a_name_defined_twice_gets_two_ids_and_calls_keep_their_definition() -> None:
    """The second definition is `#2`, and a call inside each is attributed to
    the one whose lines contain it."""
    r = resolve(duplicate_names())
    ids = [n.node_id for n in r.nodes]
    assert "dup.cbl::D.WORK" in ids and "dup.cbl::D.WORK#2" in ids
    assert len(ids) == len(set(ids))
    assert one(r, "CALLS", "dup.cbl::D.WORK", "ONE").src_id == "dup.cbl::D.WORK"
    assert one(r, "CALLS", "dup.cbl::D.WORK#2", "TWO").src_id == "dup.cbl::D.WORK#2"
    expect(
        one(r, "CALLS", "dup.cbl::D.WORK", "ONE"), "exact", "perform", "dup.cbl::D.ONE"
    )


def test_an_unresolved_edge_cannot_carry_a_target() -> None:
    with pytest.raises(ValueError, match="dst_id"):
        Edge("CALLS", "a::a", "b::b", "b", 1, "unresolved", "x")
    with pytest.raises(ValueError, match="dst_id"):
        Edge("CALLS", "a::a", None, "b", 1, "exact", "x")
    Edge("CALLS", "a::a", None, "b", 1, "unresolved", "x")
    Edge("CALLS", "a::a", "b::b", "b", 1, "heuristic", "x")
