"""A warning diagnostic is not a parse error (R2.3).

Only an error makes a file partial; the PowerBuilder parser warns about an
`on X.create` block whose X the file does not declare, and that file is still
fully parsed.
"""

from __future__ import annotations

from dataclasses import replace

from legacy_alchemy.core.model import Diagnostic

from .helpers import one
from .test_resolver_cobol import MAIN, perform, program, run

WARNING = Diagnostic("a.cbl", 50, "something to know", "warning")


def test_a_warning_does_not_make_the_file_partial() -> None:
    f = replace(program("a.cbl", "A", MAIN), diagnostics=(WARNING,))
    module = next(n for n in run(f).nodes if n.kind == "module")
    assert module.parse_status == "parsed"


def test_a_warning_does_not_make_a_missing_paragraph_partial_module() -> None:
    f = replace(
        program("a.cbl", "A", MAIN, calls=(perform("A.S1.START", "NOPE", 12),)),
        diagnostics=(WARNING,),
    )
    assert one(run(f), "CALLS", "A.S1.START", "NOPE").reason == "paragraph-not-found"
