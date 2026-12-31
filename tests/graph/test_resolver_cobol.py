"""COBOL resolver strategy: PERFORM, CALL and COPY (task 7).

Facts are written by hand in the shape QueryDrivenParser produces, so these
tests need no grammar. The last test parses the fixture for real when the COBOL
grammar is built.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from legacy_alchemy import grammars
from legacy_alchemy.core.model import (
    CallSite,
    Diagnostic,
    Include,
    ParsedFile,
    ParsedProject,
    Span,
    Unit,
    ValueBinding,
)
from legacy_alchemy.graph.resolver import ResolvedProject, resolve
from legacy_alchemy.languages import find_languages
from legacy_alchemy.parsers.project import parse_project

from .helpers import expect, one

LANGUAGES = Path(__file__).parents[2] / "src" / "legacy_alchemy" / "languages"
FIXTURE = LANGUAGES / "cobol" / "fixtures" / "basic.cbl"


def program(
    path: str,
    name: str,
    units: list[tuple[str, str, int, int]] = (),  # type: ignore[assignment]
    calls: tuple[CallSite, ...] = (),
    includes: tuple[Include, ...] = (),
    bindings: tuple[ValueBinding, ...] = (),
    partial: bool = False,
) -> ParsedFile:
    """A file with one program. units: (kind, qualified name, start, end)."""
    entities = [
        Unit("module", Path(path).stem, path, Span(path, 1, 100), None),
        Unit("program", name, name, Span(path, 1, 99), path),
    ]
    for kind, qname, start, end in units:
        parent, _, short = qname.rpartition(".")
        entities.append(Unit(kind, short, qname, Span(path, start, end), parent))
    return ParsedFile(
        path=path,
        language="cobol",
        lines=100,
        entities=tuple(entities),
        calls=calls,
        includes=includes,
        bindings=bindings,
        diagnostics=(Diagnostic(path, 50, "syntax error"),) if partial else (),
    )


def copybook(path: str) -> ParsedFile:
    return ParsedFile(path=path, language="copybook", lines=3)


def run(*files: ParsedFile) -> ResolvedProject:
    return resolve(ParsedProject(root=".", files=files))


def perform(caller: str, target: str, line: int) -> CallSite:
    return CallSite(caller, target, line, scope="local")


def call(caller: str, target: str, line: int, variable: bool = False) -> CallSite:
    form = "variable" if variable else "literal"
    return CallSite(caller, target, line, scope="program", form=form)


# ---------------------------------------------------------------------------
# PERFORM
# ---------------------------------------------------------------------------

MAIN = [
    ("section", "A.S1", 10, 40),
    ("paragraph", "A.S1.START", 11, 20),
    ("paragraph", "A.S1.READ", 21, 30),
    ("paragraph", "A.S1.EXIT", 31, 40),
    ("section", "A.S2", 41, 70),
    ("paragraph", "A.S2.START", 42, 50),
    ("paragraph", "A.S2.EXIT", 51, 70),
    ("section", "A.S3", 71, 90),
    ("paragraph", "A.S3.GO", 72, 90),
]


def test_perform_of_a_unique_paragraph_is_exact() -> None:
    r = run(program("a.cbl", "A", MAIN, calls=(perform("A.S1.START", "READ", 12),)))
    expect(
        one(r, "CALLS", "A.S1.START", "READ"), "exact", "perform", "a.cbl::A.S1.READ"
    )


def test_perform_of_a_section_is_exact() -> None:
    r = run(program("a.cbl", "A", MAIN, calls=(perform("A.S1.START", "S2", 12),)))
    expect(one(r, "CALLS", "A.S1.START", "S2"), "exact", "perform", "a.cbl::A.S2")


def test_repeated_paragraph_name_resolves_inside_the_callers_section() -> None:
    r = run(program("a.cbl", "A", MAIN, calls=(perform("A.S2.START", "EXIT", 43),)))
    expect(
        one(r, "CALLS", "A.S2.START", "EXIT"),
        "exact",
        "perform-same-section",
        "a.cbl::A.S2.EXIT",
    )


def test_repeated_paragraph_name_from_another_section_is_ambiguous() -> None:
    r = run(program("a.cbl", "A", MAIN, calls=(perform("A.S3.GO", "EXIT", 73),)))
    expect(
        one(r, "CALLS", "A.S3.GO", "EXIT"),
        "unresolved",
        "ambiguous-paragraph",
        candidates=("a.cbl::A.S1.EXIT", "a.cbl::A.S2.EXIT"),
    )


def test_missing_paragraph_is_not_found_or_unknown_when_partial() -> None:
    calls = (perform("A.S1.START", "NOPE", 12),)
    r = run(program("a.cbl", "A", MAIN, calls=calls))
    expect(one(r, "CALLS", "A.S1.START", "NOPE"), "unresolved", "paragraph-not-found")
    r = run(program("a.cbl", "A", MAIN, calls=calls, partial=True))
    expect(one(r, "CALLS", "A.S1.START", "NOPE"), "unresolved", "partial-module")


def test_perform_never_leaves_the_program() -> None:
    other = program("b.cbl", "B", [("paragraph", "B.ONLY-IN-B", 5, 9)])
    r = run(
        program("a.cbl", "A", MAIN, calls=(perform("A.S1.START", "ONLY-IN-B", 12),)),
        other,
    )
    expect(
        one(r, "CALLS", "A.S1.START", "ONLY-IN-B"), "unresolved", "paragraph-not-found"
    )


def test_perform_stays_in_its_program_when_a_file_has_two() -> None:
    path = "two.cbl"
    f = ParsedFile(
        path=path,
        language="cobol",
        lines=40,
        entities=(
            Unit("module", "two", path, Span(path, 1, 40), None),
            Unit("program", "P1", "P1", Span(path, 1, 20), path),
            Unit("paragraph", "MAIN", "P1.MAIN", Span(path, 5, 20), "P1"),
            Unit("program", "P2", "P2", Span(path, 21, 40), path),
            Unit("paragraph", "WORK", "P2.WORK", Span(path, 25, 40), "P2"),
        ),
        calls=(perform("P1.MAIN", "WORK", 6),),
    )
    expect(one(run(f), "CALLS", "P1.MAIN", "WORK"), "unresolved", "paragraph-not-found")


# ---------------------------------------------------------------------------
# CALL 'LITERAL'
# ---------------------------------------------------------------------------


def test_call_literal_finds_the_program_across_the_project() -> None:
    r = run(
        program("a.cbl", "A", MAIN, calls=(call("A.S1.START", "B", 13),)),
        program("sub/b.cbl", "B"),
    )
    expect(one(r, "CALLS", "A.S1.START", "B"), "exact", "program-call", "sub/b.cbl::B")


def test_call_literal_with_two_programs_of_that_id_is_ambiguous() -> None:
    r = run(
        program("a.cbl", "A", MAIN, calls=(call("A.S1.START", "B", 13),)),
        program("x/b.cbl", "B"),
        program("y/b.cbl", "B"),
    )
    expect(
        one(r, "CALLS", "A.S1.START", "B"),
        "unresolved",
        "ambiguous-program",
        candidates=("x/b.cbl::B", "y/b.cbl::B"),
    )


def test_call_literal_outside_the_project() -> None:
    calls = (call("A.S1.START", "CEE3ABD", 13),)
    r = run(program("a.cbl", "A", MAIN, calls=calls))
    expect(
        one(r, "CALLS", "A.S1.START", "CEE3ABD"), "unresolved", "program-not-in-project"
    )
    # a partly read file that cannot hold the target changes nothing (#30)
    r = run(
        program("a.cbl", "A", MAIN, calls=calls), program("p.cbl", "P", partial=True)
    )
    expect(
        one(r, "CALLS", "A.S1.START", "CEE3ABD"), "unresolved", "program-not-in-project"
    )


@pytest.mark.parametrize(
    "unread",
    [
        program("x/cee3abd.cbl", "OTHER", partial=True),
        # in a file read only in part, a program may seem to be inside another
        program("p.cbl", "P", [("program", "P.CEE3ABD", 40, 60)], partial=True),
    ],
    ids=["file-name", "program-id"],
)
def test_a_partly_read_file_may_hold_the_target(unread: ParsedFile) -> None:
    calls = (call("A.S1.START", "CEE3ABD", 13),)
    r = run(program("a.cbl", "A", MAIN, calls=calls), unread)
    expect(one(r, "CALLS", "A.S1.START", "CEE3ABD"), "unresolved", "partial-module")


# ---------------------------------------------------------------------------
# CALL WS-PGM
# ---------------------------------------------------------------------------

VALUE_B = ValueBinding("A", "WS-PGM", "B", 5, initial=True)


def _variable(*bindings: ValueBinding) -> ResolvedProject:
    return run(
        program(
            "a.cbl",
            "A",
            MAIN,
            calls=(call("A.S1.START", "WS-PGM", 13, variable=True),),
            bindings=bindings,
        ),
        program("b.cbl", "B"),
        program("c.cbl", "C"),
    )


def test_variable_with_one_value_and_no_writes_is_a_heuristic() -> None:
    """Likely, not certain: a write to a group containing WS-PGM is not seen."""
    r = _variable(VALUE_B)
    expect(
        one(r, "CALLS", "A.S1.START", "WS-PGM"),
        "heuristic",
        "constant-variable",
        "b.cbl::B",
    )


def test_variable_reassigned_to_another_literal_is_not_guessed() -> None:
    r = _variable(VALUE_B, ValueBinding("A.S1.READ", "WS-PGM", "C", 22, False))
    expect(
        one(r, "CALLS", "A.S1.START", "WS-PGM"),
        "unresolved",
        "variable-several-values",
        candidates=("b.cbl::B", "c.cbl::C"),
    )


def test_variable_reassigned_to_the_same_literal_is_still_not_exact() -> None:
    r = _variable(VALUE_B, ValueBinding("A.S1.READ", "WS-PGM", "B", 22, False))
    edge = one(r, "CALLS", "A.S1.START", "WS-PGM")
    assert edge.resolution == "unresolved"


def test_variable_reassigned_from_another_item_is_not_constant() -> None:
    r = _variable(VALUE_B, ValueBinding("A.S1.READ", "WS-PGM", None, 22, False))
    expect(
        one(r, "CALLS", "A.S1.START", "WS-PGM"), "unresolved", "variable-not-constant"
    )


def test_variable_without_value_is_unknown() -> None:
    r = _variable()
    expect(
        one(r, "CALLS", "A.S1.START", "WS-PGM"), "unresolved", "variable-value-unknown"
    )


# ---------------------------------------------------------------------------
# COPY
# ---------------------------------------------------------------------------


def test_copy_resolves_to_the_copybook_file() -> None:
    r = run(
        program("a.cbl", "A", includes=(Include("A", "CVACT01Y", 5),)),
        copybook("cpy/CVACT01Y.cpy"),
    )
    expect(
        one(r, "INCLUDES", "A", "CVACT01Y"),
        "exact",
        "copybook",
        "cpy/CVACT01Y.cpy::cpy.CVACT01Y",
    )


def test_copy_with_two_candidate_files_is_ambiguous() -> None:
    r = run(
        program("a.cbl", "A", includes=(Include("A", "CVACT01Y", 5),)),
        copybook("x/CVACT01Y.cpy"),
        copybook("y/cvact01y.cpy"),
    )
    edge = one(r, "INCLUDES", "A", "CVACT01Y")
    expect(edge, "unresolved", "ambiguous-copybook")
    assert len(edge.candidates) == 2


def test_copy_of_a_member_outside_the_project() -> None:
    r = run(program("a.cbl", "A", includes=(Include("A", "SQLCA", 6),)))
    expect(one(r, "INCLUDES", "A", "SQLCA"), "unresolved", "copybook-not-in-project")


# ---------------------------------------------------------------------------
# End to end with the real parser
# ---------------------------------------------------------------------------


def _cobol_built() -> bool:
    return grammars.is_built(find_languages().languages["cobol"].grammar)


@pytest.mark.skipif(
    not _cobol_built(), reason="run `legacy-alchemy grammars build cobol`"
)
def test_fixture_resolves_end_to_end(tmp_path: Path) -> None:
    (tmp_path / "basic.cbl").write_bytes(FIXTURE.read_bytes())
    (tmp_path / "CVACT01Y.cpy").write_text(
        "       01  ACCT-REC PIC X.\n", encoding="utf-8", newline="\n"
    )
    r = resolve(parse_project(tmp_path))
    start = "CBACT01C.0000-MAIN.0000-START"
    expect(
        one(r, "CALLS", start, "1000-OPEN-FILES"),
        "exact",
        "perform",
        "basic.cbl::CBACT01C.0000-MAIN.1000-OPEN-FILES",
    )
    expect(one(r, "CALLS", start, "CBACT03C"), "unresolved", "program-not-in-project")
    # WS-PGM has one VALUE and is never written; CBACT02C is not in the project.
    expect(one(r, "CALLS", start, "WS-PGM"), "unresolved", "program-not-in-project")
    expect(
        one(r, "CALLS", "CBACT01C.0000-MAIN.1000-OPEN-FILES", "WS-NEXT"),
        "unresolved",
        "variable-several-values",
    )
    expect(
        one(r, "INCLUDES", "CBACT01C", "CVACT01Y"),
        "exact",
        "copybook",
        "CVACT01Y.cpy::CVACT01Y",
    )
