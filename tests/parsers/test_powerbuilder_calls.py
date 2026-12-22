"""PowerBuilder parser: which calls are written as event calls.

The resolver lets only these reach events (tests/graph/test_resolver_pb_events.py).
"""

from __future__ import annotations

import pytest

from legacy_alchemy.parsers.registry import get_parser

PARSER = get_parser("powerbuilder")

pytestmark = pytest.mark.skipif(
    PARSER is None or not getattr(PARSER, "available", False),
    reason="the powerscript grammar is not built",
)

SOURCE = """forward
global type w_a from window
end type
end forward

global type w_a from window
end type
global w_a w_a

event open;call super::open
this.Event ue_save()
this.Post Event ue_post()
this.Dynamic Event ue_dynamic()
this.of_x(1)
this.Function of_function(1)
of_plain(1)
Open(w_b)
end event
"""


def test_event_keyword_and_call_statement_are_marked() -> None:
    assert PARSER is not None
    calls = PARSER.parse_file("w_a.srw", SOURCE).calls
    marked = {(c.callee_text, c.qualifier, c.scope): c.names_event for c in calls}
    assert marked == {
        ("OPEN", "SUPER", "any"): True,  # call super::open
        ("UE_SAVE", "THIS", "any"): True,
        ("UE_POST", "THIS", "any"): True,
        ("UE_DYNAMIC", "THIS", "any"): True,
        ("OF_X", "THIS", "any"): False,
        ("OF_FUNCTION", "THIS", "any"): False,
        ("OF_PLAIN", None, "any"): False,
        ("OPEN", None, "any"): False,  # Open(w_b): the system function
        ("W_B", None, "program"): False,
    }
    assert len(calls) == len(marked)
