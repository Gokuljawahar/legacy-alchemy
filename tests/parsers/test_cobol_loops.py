"""Inline loop control is not a call (issue #31).

The grammar reads the word after PERFORM as a paragraph name, so `PERFORM
FOREVER`, `EXIT PERFORM CYCLE` and a scope end after `EXIT PERFORM` looked like
calls.
"""

from __future__ import annotations

import pytest

from legacy_alchemy.parsers.registry import get_parser

PARSER = get_parser("cobol")

pytestmark = pytest.mark.skipif(
    PARSER is None or not getattr(PARSER, "available", False),
    reason="the cobol grammar is not built",
)

PROGRAM = """\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. LOOPS.
       PROCEDURE DIVISION.
       MAIN-PARA.
           PERFORM FOREVER
               READ IN-FILE
                   AT END
                       EXIT PERFORM
               END-READ
           END-PERFORM.
           PERFORM UNTIL DONE = 1
               IF X = 1
                   EXIT PERFORM CYCLE
               END-IF
               IF X = 2
                   EXIT PERFORM
               END-IF
           END-PERFORM.
           PERFORM END-RTN.
           perform forever
               exit perform
           end-perform.
           STOP RUN.
       END-RTN.
           DISPLAY "DONE".
"""


def test_loop_words_are_not_calls() -> None:
    assert PARSER is not None
    calls = PARSER.parse_file("loops.cbl", PROGRAM).calls
    # a paragraph may well be called END-RTN: only the reserved scope ends are not
    assert [(c.callee_text, c.line) for c in calls] == [("END-RTN", 19)]
