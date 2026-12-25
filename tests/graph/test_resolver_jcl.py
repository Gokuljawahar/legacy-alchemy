"""JCL resolver strategy: the program and the procedure each step runs.

Facts are written by hand in the shape QueryDrivenParser produces, so these
tests need no grammar. The last test parses the fixtures for real when the JCL
and COBOL grammars are built.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from legacy_alchemy.core.model import CallSite, ParsedFile, ParsedProject, Span, Unit
from legacy_alchemy.graph.resolver import ResolvedProject, resolve
from legacy_alchemy.parsers.project import parse_project
from legacy_alchemy.parsers.registry import get_parser

from .helpers import expect, one
from .test_resolver_cobol import program

PROJECT = Path(__file__).parents[1] / "fixtures" / "resolver_project"


def job(
    path: str,
    name: str,
    units: list[tuple[str, str, int, int]] = (),  # type: ignore[assignment]
    calls: tuple[CallSite, ...] = (),
) -> ParsedFile:
    """A JCL file with one job. units: (kind, qualified name, start, end)."""
    entities = [
        Unit("module", Path(path).stem, path, Span(path, 1, 50), None),
        Unit("job", name, name, Span(path, 1, 50), path),
    ]
    for kind, qname, start, end in units:
        parent, _, short = qname.rpartition(".")
        entities.append(Unit(kind, short, qname, Span(path, start, end), parent))
    return ParsedFile(
        path=path, language="jcl", lines=50, entities=tuple(entities), calls=calls
    )


def proc_file(path: str, name: str, calls: tuple[CallSite, ...] = ()) -> ParsedFile:
    """A cataloged procedure member: a PROC statement and its steps."""
    entities = (
        Unit("module", Path(path).stem, path, Span(path, 1, 5), None),
        Unit("procedure", name, name, Span(path, 1, 5), path),
        Unit("step", "S1", f"{name}.S1", Span(path, 2, 5), name),
    )
    return ParsedFile(
        path=path, language="jcl", lines=5, entities=entities, calls=calls
    )


def run(*files: ParsedFile) -> ResolvedProject:
    return resolve(ParsedProject(root=".", files=files))


def pgm(step: str, target: str, line: int) -> CallSite:
    return CallSite(step, target, line, scope="program")


def proc(step: str, target: str, line: int) -> CallSite:
    return CallSite(step, target, line, scope="any")


STEPS = [("step", "J.S1", 2, 5), ("step", "J.S2", 6, 9)]


def test_exec_pgm_runs_the_cobol_program() -> None:
    r = run(
        job("j.jcl", "J", STEPS, calls=(pgm("J.S1", "CBACT01C", 2),)),
        program("cbl/CBACT01C.cbl", "CBACT01C"),
    )
    expect(
        one(r, "CALLS", "J.S1", "CBACT01C"),
        "exact",
        "program-call",
        "cbl/CBACT01C.cbl::CBACT01C",
    )


def test_exec_pgm_with_two_programs_of_that_id_is_ambiguous() -> None:
    r = run(
        job("j.jcl", "J", STEPS, calls=(pgm("J.S1", "X", 2),)),
        program("a/x.cbl", "X"),
        program("b/x.cbl", "X"),
    )
    expect(
        one(r, "CALLS", "J.S1", "X"),
        "unresolved",
        "ambiguous-program",
        candidates=("a/x.cbl::X", "b/x.cbl::X"),
    )


def test_a_utility_is_not_in_the_project() -> None:
    r = run(job("j.jcl", "J", STEPS, calls=(pgm("J.S1", "IEFBR14", 2),)))
    expect(one(r, "CALLS", "J.S1", "IEFBR14"), "unresolved", "program-not-in-project")


def test_a_program_missing_while_cobol_is_partial_is_unknown() -> None:
    r = run(
        job("j.jcl", "J", STEPS, calls=(pgm("J.S1", "ZZZ", 2),)),
        program("x.cbl", "X", partial=True),
    )
    expect(one(r, "CALLS", "J.S1", "ZZZ"), "unresolved", "partial-module")


def test_exec_pgm_does_not_reach_a_procedure_or_another_job() -> None:
    r = run(
        job("j.jcl", "J", STEPS, calls=(pgm("J.S1", "P", 2), pgm("J.S2", "K", 6))),
        proc_file("procs/P.prc", "P"),
        job("k.jcl", "K"),
    )
    expect(one(r, "CALLS", "J.S1", "P"), "unresolved", "program-not-in-project")
    expect(one(r, "CALLS", "J.S2", "K"), "unresolved", "program-not-in-project")


def test_exec_proc_runs_the_cataloged_procedure() -> None:
    r = run(
        job("j.jcl", "J", STEPS, calls=(proc("J.S1", "SORTPROC", 2),)),
        proc_file("procs/SORTPROC.prc", "SORTPROC"),
    )
    expect(
        one(r, "CALLS", "J.S1", "SORTPROC"),
        "exact",
        "procedure",
        "procs/SORTPROC.prc::SORTPROC",
    )


def test_a_cataloged_procedure_has_the_name_of_its_file() -> None:
    """JCL Reference, EXEC: "The member name or alias of a cataloged procedure".
    The name on its PROC statement need not be unique."""
    r = run(
        job("j.jcl", "J", STEPS, calls=(proc("J.S1", "COPY", 2),)),
        proc_file("procs/COPY.prc", "COPY"),
        proc_file("procs/REPORT.prc", "COPY", calls=(proc("COPY.S1", "COPY", 3),)),
    )
    copy = ("exact", "procedure", "procs/COPY.prc::COPY")
    expect(one(r, "CALLS", "J.S1", "COPY"), *copy)
    expect(one(r, "CALLS", "COPY.S1", "COPY"), *copy)


def test_the_name_on_the_proc_statement_does_not_count() -> None:
    r = run(
        job("j.jcl", "J", STEPS, calls=(proc("J.S1", "BLDBAT", 2),)),
        proc_file("procs/BUILDBAT.prc", "BLDBAT"),
    )
    expect(one(r, "CALLS", "J.S1", "BLDBAT"), "unresolved", "procedure-not-in-project")


def test_a_cataloged_procedure_needs_no_proc_statement() -> None:
    entities = (
        Unit("module", "NIGHT", "procs/night.prc", Span("procs/night.prc", 1, 5), None),
        Unit("step", "S1", "S1", Span("procs/night.prc", 1, 5), "procs/night.prc"),
    )
    r = run(
        job("j.jcl", "J", STEPS, calls=(proc("J.S1", "NIGHT", 2),)),
        job("jobs/DAY.jcl", "K"),
        ParsedFile(path="procs/night.prc", language="jcl", lines=5, entities=entities),
    )
    expect(
        one(r, "CALLS", "J.S1", "NIGHT"),
        "exact",
        "procedure",
        "procs/night.prc::procs/night.prc",
    )


def test_a_file_with_a_job_is_not_a_procedure() -> None:
    r = run(
        job("j.jcl", "J", STEPS, calls=(proc("J.S1", "K", 2),)),
        job("K.jcl", "K", [("procedure", "K.K", 2, 4)]),
    )
    expect(one(r, "CALLS", "J.S1", "K"), "unresolved", "procedure-not-in-project")


def test_a_step_often_has_the_name_of_its_procedure() -> None:
    units = [("step", "J.P", 2, 5)]
    r = run(
        job("j.jcl", "J", units, calls=(proc("J.P", "P", 2),)),
        proc_file("procs/P.prc", "P"),
    )
    expect(one(r, "CALLS", "J.P", "P"), "exact", "procedure", "procs/P.prc::P")


def test_an_in_stream_procedure_wins_over_a_cataloged_one() -> None:
    units = [("procedure", "J.P", 2, 4), ("step", "J.S1", 5, 9)]
    r = run(
        job("j.jcl", "J", units, calls=(proc("J.S1", "P", 5),)),
        proc_file("procs/P.prc", "P"),
    )
    expect(one(r, "CALLS", "J.S1", "P"), "exact", "procedure", "j.jcl::J.P")


def test_two_cataloged_procedures_of_one_name_are_ambiguous() -> None:
    r = run(
        job("j.jcl", "J", STEPS, calls=(proc("J.S1", "P", 2),)),
        proc_file("lib1/P.prc", "P"),
        proc_file("lib2/P.prc", "P"),
    )
    expect(
        one(r, "CALLS", "J.S1", "P"),
        "unresolved",
        "ambiguous-procedure",
        candidates=("lib1/P.prc::P", "lib2/P.prc::P"),
    )


def test_exec_proc_does_not_reach_a_cobol_program() -> None:
    r = run(
        job("j.jcl", "J", STEPS, calls=(proc("J.S1", "CBACT01C", 2),)),
        program("CBACT01C.cbl", "CBACT01C"),
    )
    expect(
        one(r, "CALLS", "J.S1", "CBACT01C"), "unresolved", "procedure-not-in-project"
    )


def _built() -> bool:
    return all(
        getattr(get_parser(lang), "available", False) for lang in ("jcl", "cobol")
    )


@pytest.mark.skipif(
    not _built(), reason="run `legacy-alchemy grammars build jcl cobol`"
)
def test_fixture_answers_which_job_runs_a_program() -> None:
    r = resolve(parse_project(PROJECT))
    by_id = {n.node_id: n for n in r.nodes}
    runners = {
        e.src_id
        for e in r.edges
        if e.kind == "CALLS" and e.dst_id == "cobol/CBACT01C.cbl::CBACT01C"
    }
    jobs = set()
    for src in runners:
        node = by_id[src]
        while node.kind != "job" and node.parent_id is not None:
            node = by_id[node.parent_id]
        jobs.add(node.node_id)
    assert jobs == {"jcl/NIGHTLY.jcl::NIGHTLY"}
    expect(
        one(r, "CALLS", "NIGHTLY.STEP030", "SORTPROC"),
        "exact",
        "procedure",
        "jcl/SORTPROC.prc::SORTPROC",
    )
    expect(
        one(r, "CALLS", "NIGHTLY.STEP020", "POSTPROC"),
        "exact",
        "procedure",
        "jcl/NIGHTLY.jcl::NIGHTLY.POSTPROC",
    )
