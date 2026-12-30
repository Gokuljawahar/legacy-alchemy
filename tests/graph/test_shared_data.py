"""Which dataset a COBOL file is: the DD statement of the step that runs the program.

The expected results follow IBM's "z/OS MVS JCL Reference" (procedures and
symbols, DD statement) and "Enterprise COBOL Language Reference" (ASSIGN
clause). They were written down before the resolver could do any of it.
"""

from __future__ import annotations

import pytest

from legacy_alchemy.core.model import ParsedFile, ParsedProject
from legacy_alchemy.graph.resolver import Edge, ResolvedProject, resolve
from legacy_alchemy.graph.resolver.data import resolve_accesses
from legacy_alchemy.graph.resolver.index import Index
from legacy_alchemy.parsers.registry import default_registry, get_parser

pytestmark = pytest.mark.skipif(
    not all(getattr(get_parser(x), "available", False) for x in ("jcl", "cobol")),
    reason="run `legacy-alchemy grammars build jcl cobol`",
)

PROGRAM = """\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. {name}.
       ENVIRONMENT DIVISION.
       INPUT-OUTPUT SECTION.
       FILE-CONTROL.
           SELECT IN-F ASSIGN TO {assign}.
       DATA DIVISION.
       FILE SECTION.
       FD  IN-F.
       01  IN-REC                  PIC X(80).
       WORKING-STORAGE SECTION.
       01  WS-PGM                  PIC X(8) VALUE 'READER'.
       PROCEDURE DIVISION.
       MAIN-PARA.
           {statement}
"""


def program(name: str, statement: str = "READ IN-F.", assign: str = "INFILE") -> str:
    return PROGRAM.format(name=name, statement=statement, assign=assign)


def job(*lines: str, name: str = "J1") -> str:
    return "\n".join((f"//{name} JOB 'X'", *lines)) + "\n"


def _parse(jcl: dict[str, str], cobol: dict[str, str]) -> list[ParsedFile]:
    files = []
    for language, extension, texts in (("jcl", "jcl", jcl), ("cobol", "cbl", cobol)):
        parser = get_parser(language)
        assert parser is not None
        for name, text in texts.items():
            files.append(parser.parse_file(f"{name}.{extension}", text))
    return files


def _resolve(jcl: dict[str, str], cobol: dict[str, str]) -> ResolvedProject:
    return resolve(ParsedProject(root=".", files=tuple(_parse(jcl, cobol))))


def _files(texts: tuple[str, ...]) -> dict[str, str]:
    """Each text by the name on its first line, `//J1 JOB` or `//COPY PROC`."""
    files = {text[2:].split()[0]: text for text in texts}
    assert len(files) == len(texts)
    return files


def programs_use(
    *jobs: str, cobol: dict[str, str] | None = None
) -> list[tuple[str, str, str, str]]:
    """(program, op, dataset, how sure) for every dataset a program uses."""
    texts = cobol or {"READER": program("READER")}
    done = _resolve(_files(jobs), texts)
    return [
        (a.src_id.partition("::")[2].partition(".")[0], a.op, a.store.name)
        + (a.resolution,)
        for a in done.accesses
        if a.reason == "external-name" and a.store is not None
    ]


def steps_use(*jobs: str) -> list[tuple[str, str, str | None, str]]:
    """(step, op, dataset, reason) for every DD statement with a dataset."""
    done = _resolve(_files(jobs), {})
    return [
        (
            a.src_id.partition("::")[2],
            a.op,
            a.store.name if a.store else None,
            a.reason,
        )
        for a in done.accesses
    ]


def reads(*datasets: str, sure: str = "exact") -> list[tuple[str, str, str, str]]:
    return [("READER", "read", d, sure) for d in datasets]


RUN = "//S1 EXEC PGM=READER"


# -- the DD name --------------------------------------------------------------


def test_a_file_is_the_dataset_of_the_step_that_runs_the_program() -> None:
    done = _resolve(
        {"j1": job(RUN, "//INFILE DD DSN=PROD.TRANS,DISP=SHR")},
        {"READER": program("READER")},
    )
    (found,) = [a for a in done.accesses if a.reason == "external-name"]
    assert found.src_id == "READER.cbl::READER.MAIN-PARA"
    assert found.dst_ref == "INFILE"
    assert found.line == 15
    assert found.store is not None
    assert (found.store.kind, found.store.qualifier) == ("dataset", "")


def test_two_programs_share_a_dataset_under_different_names() -> None:
    first = job("//S1 EXEC PGM=WRITER", "//OUTDD DD DSN=PROD.DAY,DISP=(NEW,CATLG)")
    second = job(RUN, "//INFILE DD DSN=PROD.DAY,DISP=SHR", name="J2")
    found = programs_use(
        first,
        second,
        cobol={
            "READER": program("READER"),
            "WRITER": program("WRITER", "WRITE IN-REC.", "OUTDD"),
        },
    )
    assert sorted(found) == [
        ("READER", "read", "PROD.DAY", "exact"),
        ("WRITER", "write", "PROD.DAY", "exact"),
    ]


@pytest.mark.parametrize(
    "assign",
    ["INFILE", "UT-S-INFILE", "S-INFILE", "AS-INFILE", "infile", "'INFILE'"],
)
def test_the_dd_name_is_the_last_part_of_the_assignment_name(assign: str) -> None:
    text = job(RUN, "//INFILE DD DSN=PROD.TRANS,DISP=SHR")
    cobol = {"READER": program("READER", assign=assign)}
    assert programs_use(text, cobol=cobol) == reads("PROD.TRANS")


def test_a_file_that_is_declared_twice_is_not_guessed() -> None:
    twice = "SELECT IN-F ASSIGN TO INFILE.\n           SELECT IN-F ASSIGN TO B."
    cobol = program("READER").replace("SELECT IN-F ASSIGN TO INFILE.", twice)
    text = job(RUN, "//INFILE DD DSN=PROD.A,DISP=SHR", "//B DD DSN=PROD.B,DISP=SHR")
    assert programs_use(text, cobol={"READER": cobol}) == []


def test_a_record_that_may_belong_to_another_file_stays_likely() -> None:
    """Part of the source was not read: see the rule of the COBOL files."""
    cobol = program("READER", "WRITE IN-REC.") + "           ) ( .\n"
    text = job(RUN, "//INFILE DD DSN=PROD.A,DISP=SHR")
    expected = [("READER", "write", "PROD.A", "heuristic")]
    assert programs_use(text, cobol={"READER": cobol}) == expected


def test_only_the_step_that_runs_the_program_counts() -> None:
    other = job("//S1 EXEC PGM=IEFBR14", "//INFILE DD DSN=PROD.A,DISP=SHR", RUN)
    assert programs_use(other) == []


def test_each_job_gives_its_own_dataset() -> None:
    texts = [
        job(RUN, f"//INFILE DD DSN={d},DISP=SHR", name=n)
        for n, d in (("J1", "PROD.A"), ("J2", "PROD.B"))
    ]
    assert programs_use(*texts) == reads("PROD.A", "PROD.B")


def test_a_dd_without_a_name_continues_the_one_above() -> None:
    text = job(
        RUN,
        "//INFILE DD DSN=PROD.A,DISP=SHR",
        "//* a comment does not end it",
        "//       DD DSN=PROD.B,DISP=SHR",
        "//       DD DSN='PROD.C',DISP=SHR",
        "//OTHER  DD DSN=PROD.D,DISP=SHR",
    )
    assert programs_use(text) == reads("PROD.A", "PROD.B", "PROD.C")


def test_of_two_dd_statements_with_one_name_the_first_counts() -> None:
    text = job(
        RUN, "//INFILE DD DSN=PROD.A,DISP=SHR", "//INFILE DD DSN=PROD.B,DISP=SHR"
    )
    assert programs_use(text) == reads("PROD.A")
    # the system creates and deletes the second one all the same
    assert [s[2] for s in steps_use(text)] == ["PROD.A", "PROD.B"]


@pytest.mark.parametrize(
    "operand", ["DUMMY", "*", "SYSOUT=*", "DSN=NULLFILE,DISP=SHR", "PATH='/u/x'"]
)
def test_not_every_dd_is_a_dataset(operand: str) -> None:
    text = job(RUN, f"//INFILE DD {operand}", "//OTHER DD DSN=PROD.A,DISP=SHR")
    assert programs_use(text) == []
    assert [s[2] for s in steps_use(text)] == ["PROD.A"]


def test_nothing_after_a_dummy_is_read() -> None:
    text = job(RUN, "//INFILE DD DUMMY", "// DD DSN=PROD.A,DISP=SHR")
    assert programs_use(text) == []


def test_a_step_without_a_name_is_a_step_of_its_own() -> None:
    text = job(
        "//S1 EXEC PGM=IEFBR14",
        "//INFILE DD DSN=PROD.A,DISP=SHR",
        "// EXEC PGM=READER",
        "//INFILE DD DSN=PROD.B,DISP=SHR",
    )
    assert programs_use(text) == reads("PROD.B")
    assert [s[0] for s in steps_use(text)] == ["J1.S1", "J1.READER"]


def test_a_dd_statement_before_the_first_step_belongs_to_the_job() -> None:
    text = job("//JOBLIB DD DSN=PROD.LOAD,DISP=SHR", RUN)
    assert steps_use(text) == [("J1", "access", "PROD.LOAD", "named-store")]


def test_generations_of_a_group_are_one_dataset() -> None:
    texts = [
        job(RUN, f"//INFILE DD DSN=PROD.GDG({n}),DISP=SHR", name=f"J{i}")
        for i, n in enumerate(("+1", "0", "-1"))
    ]
    assert programs_use(*texts) == reads("PROD.GDG")


# -- programs that are run indirectly -----------------------------------------


def test_the_dd_statements_hold_for_the_programs_it_calls() -> None:
    text = job("//S1 EXEC PGM=MAIN", "//INFILE DD DSN=PROD.A,DISP=SHR")
    for statement, sure in (
        ("CALL 'READER'.", "exact"),
        ("CALL WS-PGM.", "heuristic"),
    ):
        cobol = {
            "MAIN": program("MAIN", statement, "OTHER"),
            "READER": program("READER"),
        }
        assert programs_use(text, cobol=cobol) == reads("PROD.A", sure=sure)


def test_the_surest_of_several_ways_counts() -> None:
    lines = ("//INFILE DD DSN=PROD.A,DISP=SHR",)
    text = job("//S1 EXEC PGM=MAIN", *lines, "//S2 EXEC PGM=READER", *lines)
    cobol = {"MAIN": program("MAIN", "CALL WS-PGM."), "READER": program("READER")}
    assert programs_use(text, cobol=cobol) == reads("PROD.A")


def test_programs_that_call_each_other_end() -> None:
    text = job("//S1 EXEC PGM=MAIN", "//INFILE DD DSN=PROD.A,DISP=SHR")
    cobol = {
        "MAIN": program("MAIN", "CALL 'READER'.", "OTHER"),
        "READER": program("READER", "CALL 'MAIN'. READ IN-F."),
    }
    assert programs_use(text, cobol=cobol) == reads("PROD.A")


def test_a_call_to_something_that_is_no_program_leads_nowhere() -> None:
    """A stored procedure, for example. READER runs in the other step only."""
    text = job(
        "//S1 EXEC PGM=MAIN", "//INFILE DD DSN=PROD.A,DISP=SHR", "//S2 EXEC PGM=READER"
    )
    parsed = _parse(
        {"J1": text},
        {"MAIN": program("MAIN", "CONTINUE."), "READER": program("READER")},
    )
    index = Index(ParsedProject(root=".", files=tuple(parsed)))
    main, reader = "MAIN.cbl::MAIN", "READER.cbl::READER"
    calls = [
        ("J1.jcl::J1.S1", main),
        ("J1.jcl::J1.S2", reader),
        (main, "MAIN.cbl::MAIN.cbl"),
    ]
    edges = [Edge("CALLS", a, b, "X", 1, "exact", "test") for a, b in calls]
    (jcl,) = [r for r in default_registry().resolvers() if "jcl" in r.languages]
    found = resolve_accesses(index, edges, [jcl])
    assert [a for a in found if a.reason == "external-name"] == []


def test_a_program_started_through_tso() -> None:
    text = job(
        "//S1 EXEC PGM=IKJEFT01",
        "//INFILE DD DSN=PROD.A,DISP=SHR",
        "//SYSTSIN DD *",
        "  DSN SYSTEM(DB2P)",
        "  RUN  PROGRAM(READER) -",
        "       PLAN(X)",
        "  RUN PROG(OTHER) PLAN(X)",
        "  END",
        "/*",
    )
    assert programs_use(text) == reads("PROD.A")
    done = _resolve({"j1": text}, {"READER": program("READER")})
    calls = [(e.dst_ref, e.line, e.dst_id) for e in done.edges if e.kind == "CALLS"]
    assert calls == [
        ("IKJEFT01", 2, None),
        ("READER", 6, "READER.cbl::READER"),
        ("OTHER", 8, None),
    ]


@pytest.mark.parametrize("parm", ["'BMP,READER,PSB1'", "(DLI,READER,PSB1)"])
def test_a_program_started_through_ims(parm: str) -> None:
    text = job(f"//S1 EXEC PGM=DFSRRC00,PARM={parm}", "//INFILE DD DSN=PROD.A,DISP=SHR")
    assert programs_use(text) == reads("PROD.A")


# -- procedures ---------------------------------------------------------------

PROCEDURE = (
    "//COPY PROC HLQ=TEST",
    "//P1 EXEC PGM=READER",
    "//INFILE DD DSN=&HLQ..IN,DISP=SHR",
    "//P2 EXEC PGM=IEFBR14",
    "//INFILE DD DSN=PROC.TWO,DISP=SHR",
    "// PEND",
)


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        # a statement for a step of the procedure replaces its dataset
        (("//P1.INFILE DD DSN=JOB.A,DISP=SHR",), ["JOB.A"]),
        # without a step: the first one
        (("//INFILE DD DSN=JOB.A,DISP=SHR",), ["JOB.A"]),
        # without a step, after one that names a step: that one
        (("//P2.X DD DUMMY", "//INFILE DD DSN=JOB.A,DISP=SHR"), ["TEST.IN"]),
        (("//P2.INFILE DD DSN=JOB.A,DISP=SHR",), ["TEST.IN"]),
        # DUMMY and SYSOUT take the dataset away
        (("//P1.INFILE DD DUMMY",), []),
        (("//P1.INFILE DD SYSOUT=*",), []),
        # other parameters do not
        (("//P1.INFILE DD UNIT=TAPE",), ["TEST.IN"]),
        # one more dataset after the first
        (
            ("//P1.INFILE DD DSN=JOB.A,DISP=SHR", "// DD DSN=JOB.B,DISP=SHR"),
            ["JOB.A", "JOB.B"],
        ),
        # a statement that says nothing leaves the one in its place as it is
        (("//P1.INFILE DD", "// DD DSN=JOB.B,DISP=SHR"), ["TEST.IN", "JOB.B"]),
        # of two for one statement, the first counts
        (
            ("//P1.INFILE DD DSN=JOB.A,DISP=SHR", "//INFILE DD DSN=JOB.B,DISP=SHR"),
            ["JOB.A"],
        ),
        # a step that the procedure does not have
        (("//P9.INFILE DD DSN=JOB.A,DISP=SHR",), ["TEST.IN"]),
    ],
)
def test_a_job_changes_the_dd_statements_of_a_procedure(
    change: tuple[str, ...], expected: list[str]
) -> None:
    text = job(*PROCEDURE, "//S1 EXEC PROC=COPY", *change)
    assert programs_use(text) == reads(*expected)


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ((), ["PROC.A", "PROC.B", "PROC.C"]),
        (("DSN=JOB.A,DISP=SHR",), ["JOB.A", "PROC.B", "PROC.C"]),
        (("", "DSN=JOB.B,DISP=SHR"), ["PROC.A", "JOB.B", "PROC.C"]),
        (("DSN=JOB.A,DISP=SHR", "DUMMY"), ["JOB.A"]),
    ],
)
def test_datasets_that_are_read_in_turn_are_replaced_by_position(
    change: tuple[str, ...], expected: list[str]
) -> None:
    names = ("//P1.INFILE", "//", "//")
    text = job(
        "//COPY PROC",
        "//P1 EXEC PGM=READER",
        "//INFILE DD DSN=PROC.A,DISP=SHR",
        "// DD DSN=PROC.B,DISP=SHR",
        "// DD DSN=PROC.C,DISP=SHR",
        "// PEND",
        "//S1 EXEC COPY",
        *(f"{name} DD {what}" for name, what in zip(names, change, strict=False)),
    )
    assert sorted(programs_use(text)) == sorted(reads(*expected))


@pytest.mark.parametrize(
    ("lines", "expected"),
    [
        (("//S1 EXEC COPY",), "TEST.IN"),  # the default
        (("//S1 EXEC COPY,HLQ=PROD",), "PROD.IN"),
        (("//S1 EXEC COPY,HLQ='PROD.X'",), "PROD.X.IN"),
        # the default of the procedure is stronger than a SET outside
        (("// SET HLQ=PROD", "//S1 EXEC COPY"), "TEST.IN"),
        (("// SET Q=PROD", "//S1 EXEC COPY,HLQ=&Q"), "PROD.IN"),
        (("//S1 EXEC COPY,", "//  HLQ=PROD"), "PROD.IN"),
        # a library or a group of generations is one dataset
        (("//S1 EXEC COPY,HLQ='PROD.LIB(X)'",), "PROD.LIB"),
    ],
)
def test_the_symbols_of_a_procedure(lines: tuple[str, ...], expected: str) -> None:
    assert programs_use(job(*PROCEDURE, *lines)) == reads(expected)


def test_each_caller_of_a_procedure_gives_its_own_values() -> None:
    procedure = "\n".join(PROCEDURE[:-1]) + "\n"
    found = programs_use(
        procedure,
        job("//S1 EXEC COPY,HLQ=PROD"),
        job("//S1 EXEC COPY,HLQ=COPY2", name="J2"),
    )
    assert found == reads("PROD.IN", "COPY2.IN")


def test_the_defaults_of_a_procedure_nobody_calls_are_likely() -> None:
    procedure = "\n".join(PROCEDURE[:-1]) + "\n"
    assert programs_use(procedure) == reads("TEST.IN", sure="heuristic")
    assert steps_use(procedure) == [
        ("COPY.P1", "access", "TEST.IN", "symbol-default"),
        ("COPY.P2", "access", "PROC.TWO", "named-store"),
    ]


def test_the_defaults_do_not_count_when_another_procedure_gives_a_value() -> None:
    procedure = "\n".join(PROCEDURE[:-1]) + "\n"
    outer = "//OUTER PROC\n//O1 EXEC COPY,HLQ=PROD\n"
    assert programs_use(procedure, outer) == reads("PROD.IN", sure="heuristic")


def test_a_procedure_without_a_proc_statement() -> None:
    steps = f"{RUN}\n//INFILE DD DSN=&HLQ..IN,DISP=SHR\n"
    text = job("//S1 EXEC NIGHT,HLQ=PROD")
    done = _resolve({"NIGHT": steps, "J1": text}, {"READER": program("READER")})
    names = {a.store.name if a.store else None for a in done.accesses}
    assert names == {"IN-F", "PROD.IN"}


def test_a_procedure_inside_a_procedure_gets_the_values_around_it() -> None:
    text = job(
        "//INNER PROC",
        "//P1 EXEC PGM=READER",
        "//INFILE DD DSN=&HLQ..IN,DISP=SHR",
        "// PEND",
        "//OUTER PROC HLQ=TEST",
        "//O1 EXEC INNER",
        "// PEND",
        "//S1 EXEC OUTER,HLQ=PROD",
    )
    assert programs_use(text) == reads("PROD.IN")


def test_a_job_changes_a_procedure_inside_a_procedure() -> None:
    text = job(
        *PROCEDURE,
        "//OUTER PROC",
        "//O1 EXEC COPY",
        "// PEND",
        "//S1 EXEC OUTER",
        "//O1.INFILE DD DSN=JOB.A,DISP=SHR",
    )
    assert programs_use(text) == reads("JOB.A")


def test_a_default_that_means_no_dataset() -> None:
    text = job(
        "//COPY PROC IN=NULLFILE",
        "//P1 EXEC PGM=READER",
        "//INFILE DD DSN=&IN,DISP=SHR",
        "// PEND",
        "//S1 EXEC COPY",
    )
    assert programs_use(text) == []
    assert programs_use(text + "//S2 EXEC COPY,IN=JOB.A\n") == reads("JOB.A")


def test_procedures_that_call_each_other_end() -> None:
    text = job(
        "//ONE PROC",
        "//P1 EXEC TWO",
        "//X DD DSN=PROD.A,DISP=SHR",
        "// PEND",
        "//TWO PROC",
        "//P1 EXEC ONE",
        "// PEND",
    )
    uses = ("J1.ONE.P1", "access", "PROD.A", "named-store")
    assert steps_use(text) == steps_use(text + "//S1 EXEC ONE\n") == [uses]


# -- symbols in a job ---------------------------------------------------------


def test_symbols_have_the_value_of_the_last_set_above() -> None:
    text = job(
        "// SET ENV=PROD",
        "// SET HLQ=&ENV..ACCT,D=DAY",
        RUN,
        "//INFILE DD DSN=&HLQ..&D.1,DISP=SHR",
        "// SET HLQ=LATER",
        "//S2 EXEC PGM=IEFBR14",
        "//X DD DSN=&HLQ..A,DISP=OLD",
    )
    assert programs_use(text) == reads("PROD.ACCT.DAY1")
    assert steps_use(text) == [
        ("J1.S1", "access", "PROD.ACCT.DAY1", "symbol-value"),
        ("J1.S2", "access", "LATER.A", "symbol-value"),
    ]


def test_a_symbol_without_a_value_is_not_guessed() -> None:
    text = job(RUN, "//INFILE DD DSN=&SYSUID..IN,DISP=SHR")
    assert programs_use(text) == []
    assert steps_use(text) == [("J1.S1", "access", None, "variable-value-unknown")]


def test_a_name_that_refers_to_another_statement_is_not_guessed() -> None:
    text = job(RUN, "//INFILE DD DSN=*.S0.OUT,DISP=SHR")
    assert steps_use(text) == [("J1.S1", "access", None, "variable-value-unknown")]


def test_a_symbol_with_two_possible_values_is_not_guessed() -> None:
    # in a changed DD statement, the manual does not say which value counts
    text = job(
        *PROCEDURE,
        "// SET HLQ=PROD",
        "//S1 EXEC COPY,HLQ=OTHER",
        "//P1.INFILE DD DSN=&HLQ..NEW,DISP=SHR",
    )
    assert programs_use(text) == []


# -- what a step does with a dataset ------------------------------------------


@pytest.mark.parametrize(
    ("disposition", "op"),
    [
        # SHR and OLD say who else may use it at the same time, not what is done
        (",DISP=SHR", "access"),
        (",DISP=OLD", "access"),
        (",DISP=(OLD,KEEP)", "access"),
        ("", "access"),
        (",DISP=(NEW,CATLG,DELETE)", "write"),
        (",DISP=(,CATLG)", "write"),
        (",DISP=MOD", "write"),
        (",DISP=(NEW,DELETE)", "access"),
        (",DISP=(OLD,DELETE)", "delete"),
        (",DISP=(OLD,\n//   DELETE)", "delete"),
        (",DISP=(MOD,DELETE,DELETE)", "delete"),
    ],
)
def test_the_disposition_says_what_a_step_does(disposition: str, op: str) -> None:
    text = job("//S1 EXEC PGM=IEFBR14", f"//X DD DSN=PROD.A{disposition}")
    assert steps_use(text) == [("J1.S1", op, "PROD.A", "named-store")]


def test_a_temporary_dataset_belongs_to_its_job() -> None:
    lines = (
        "//S1 EXEC PGM=IEFBR14",
        "//X DD DSN=&&WORK,DISP=(NEW,PASS)",
        "//S2 EXEC PGM=IEFBR14",
        "//Y DD DSN=&&WORK,DISP=(OLD,DELETE)",
    )
    # the two jobs have the same name, as copies in several libraries do
    done = _resolve({"a": job(*lines), "b": job(*lines)}, {})
    stores = [a.store for a in done.accesses]
    assert stores[0] == stores[1] and stores[2] == stores[3]
    assert stores[0] != stores[2]
