"""READ, WRITE, REWRITE and DELETE on ordinary COBOL files.

The expected facts of `files.cbl` were listed by hand before the query was
written. A record names its file only through the FD above it, so a record
whose FD is not certain gets no file.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from legacy_alchemy.core.model import ParsedFile, ParsedProject
from legacy_alchemy.graph.resolver import resolve
from legacy_alchemy.parsers.registry import get_parser

PARSER = get_parser("cobol")
FIXTURE = Path("src/legacy_alchemy/languages/cobol/fixtures/files.cbl")

pytestmark = pytest.mark.skipif(
    PARSER is None or not getattr(PARSER, "available", False),
    reason="the cobol grammar is not built",
)


def _parse(text: str) -> ParsedFile:
    assert PARSER is not None
    return PARSER.parse_file("files.cbl", text)


def _edges(text: str) -> list[tuple[str, str, str, str | None, str, str]]:
    """(paragraph, op, as written, program.file, resolution, reason)"""
    done = resolve(ParsedProject(root=".", files=(_parse(text),)))
    return [
        (
            a.src_id.rpartition(".")[2],
            a.op,
            a.dst_ref,
            f"{a.store.qualifier}.{a.store.name}" if a.store else None,
            a.resolution,
            a.reason,
        )
        for a in done.accesses
    ]


def test_every_file_statement_of_the_sample() -> None:
    text = FIXTURE.read_text(encoding="utf-8")
    assert _parse(text).diagnostics == ()
    tran, acct, sort = "POSTING.TRAN-FILE", "POSTING.ACCT-FILE", "POSTING.SORT-FILE"
    report = "POSTING.REPORT-FILE"
    named, record = "named-store", "record-of-file"
    lost = ("unresolved", "store-not-declared")
    assert _edges(text) == [
        ("1000-READ", "read", "TRAN-FILE", tran, "exact", named),
        ("2000-UPDATE", "update", "ACCT-REC", acct, "exact", record),
        ("2000-UPDATE", "write", "ACCT-REC-SHORT", acct, "exact", record),
        ("2000-UPDATE", "delete", "ACCT-FILE", acct, "exact", named),
        # its record is in a copybook
        ("3000-REPORT", "write", "RPT-LINE", None, *lost),
        # the copybook before it might hold another FD
        ("3000-REPORT", "write", "AFTER-COPY-REC", None, *lost),
        ("4000-SORT", "write", "REPORT-FILE", report, "exact", named),
        ("4000-SORT", "read", "TRAN-FILE", tran, "exact", named),
        ("4000-SORT", "write", "SORT-REC", sort, "exact", record),
        ("4000-SORT", "read", "SORT-FILE", sort, "exact", named),
    ]


PROGRAM = """\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. {name}.
       ENVIRONMENT DIVISION.
       INPUT-OUTPUT SECTION.
       FILE-CONTROL.
           SELECT {name}-FILE ASSIGN TO INFILE.
       DATA DIVISION.
       FILE SECTION.
       FD  {name}-FILE.
       01  IO-REC                  PIC X(80).
       PROCEDURE DIVISION.
       MAIN-PARA.
           {statement}
"""


def test_every_write_of_a_record_has_its_file() -> None:
    text = PROGRAM.format(name="ONE", statement="WRITE IO-REC.")
    text += "           WRITE IO-REC.\n           REWRITE IO-REC.\n"
    assert [e[3] for e in _edges(text)] == ["ONE.ONE-FILE"] * 3


def test_one_dd_name_in_two_programs_is_not_one_file() -> None:
    # only the JCL says which dataset INFILE is, in each step
    files = []
    for name in ("ONE", "TWO"):
        text = PROGRAM.format(name=name, statement="WRITE IO-REC.")
        assert PARSER is not None
        files.append(PARSER.parse_file(f"{name}.cbl", text))
    done = resolve(ParsedProject(root=".", files=tuple(files)))
    assert len({a.store for a in done.accesses}) == 2


@pytest.mark.parametrize("end", ["", "       END PROGRAM ONE.\n"])
def test_a_second_program_never_uses_the_record_of_the_first(end: str) -> None:
    # the grammar reads the second program as a part of the first
    first = PROGRAM.format(name="ONE", statement="GOBACK.")
    second = PROGRAM.format(name="TWO", statement="WRITE IO-REC.")
    writes = [e for e in _edges(first + end + second) if e[1] == "write"]
    assert all(store != "ONE.ONE-FILE" for _, _, _, store, _, _ in writes)


def test_a_record_after_an_unreadable_line_has_no_file() -> None:
    text = PROGRAM.format(name="ONE", statement="WRITE IO-REC.").replace(
        "       01  IO-REC", "       ?? (( FD LOST-FILE ))\n       01  IO-REC"
    )
    for _, _, _, store, resolution, _ in _edges(text):
        assert store is None and resolution == "unresolved"


def test_a_record_in_a_file_read_only_in_part_is_likely_not_certain() -> None:
    text = PROGRAM.format(name="ONE", statement="WRITE IO-REC.") + (
        "       LAST-PARA.\n           START ONE-FILE KEY IS EQUAL TO IO-REC.\n"
    )
    assert _parse(text).diagnostics != ()
    assert ("MAIN-PARA", "write", "IO-REC", "ONE.ONE-FILE") + (
        "heuristic",
        "record-of-file",
    ) in _edges(text)


def test_a_file_that_is_not_declared_is_not_guessed() -> None:
    # free-format source is misread, and then the "program" can be any word
    text = PROGRAM.format(name="ONE", statement="READ LOST-FILE.")
    assert [e[2:5] for e in _edges(text)] == [("LOST-FILE", None, "unresolved")]


def test_one_record_name_under_two_files_is_not_guessed() -> None:
    text = PROGRAM.format(name="ONE", statement="WRITE IO-REC.").replace(
        "       PROCEDURE DIVISION.",
        "       FD  OTHER-FILE.\n       01  IO-REC PIC X.\n       PROCEDURE DIVISION.",
    )
    assert [e[3:5] for e in _edges(text)] == [(None, "unresolved")]


@pytest.mark.parametrize(
    ("statement", "expected"),
    [
        ("SORT W ON ASCENDING KEY K USING A B GIVING C.", ["read A", "read B"]),
        ("MERGE W ON ASCENDING KEY K USING A, B GIVING C.", ["read A", "read B"]),
        ("SORT W ASCENDING KEY K INPUT PROCEDURE P GIVING C.", []),
        ("SORT W ASCENDING KEY K USING A OUTPUT PROCEDURE P.", ["read A"]),
        ("SORT WS-TABLE ASCENDING KEY K.", []),
    ],
)
def test_sort_and_merge_name_what_they_read_and_write(
    statement: str, expected: list[str]
) -> None:
    found = PROGRAM.format(name="ONE", statement=statement)
    if "GIVING" in statement:
        expected = [*expected, "write C"]
    assert sorted(f"{e[1]} {e[2]}" for e in _edges(found)) == expected


@pytest.mark.parametrize(
    ("assign", "external"),
    [
        ("INFILE", "INFILE"),
        ("UT-S-INFILE", "INFILE"),
        ("'infile'", "INFILE"),
        ("USING WS-NAME", None),  # a data item: known only when it runs
        ("FIRST SECOND", None),  # the grammar loses the first one
    ],
)
def test_the_name_of_a_file_outside_the_program(
    assign: str, external: str | None
) -> None:
    text = PROGRAM.format(name="ONE", statement="READ ONE-FILE.")
    parsed = _parse(text.replace("TO INFILE", f"TO {assign}"))
    (file,) = [u for u in parsed.units if u.kind == "file"]
    assert file.external == external
