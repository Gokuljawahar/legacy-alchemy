"""PowerBuilder overloads: choose by parameter count, never by the first match.

Facts are hand-written in the shape QueryDrivenParser produces: each function
carries its parameter types, each call its argument count, and a second
function of one name gets `#2` in its qualified name.
"""

from __future__ import annotations

from pathlib import Path

from legacy_alchemy.core.model import CallSite, ParsedFile, ParsedProject, Span, Unit
from legacy_alchemy.graph.resolver import ResolvedProject, resolve

from .helpers import expect, one

Fn = tuple[str, int, tuple[str, ...] | None]  # (qualified name, line, parameters)


def pb(
    path: str, name: str, base: str, fns: list[Fn], calls: tuple[CallSite, ...] = ()
) -> ParsedFile:
    entities = [
        Unit("module", Path(path).stem, path, Span(path, 1, 900), None),
        Unit("object", name, name, Span(path, 1, 899), path, bases=(base,)),
    ]
    for qname, start, params in fns:
        short = qname.split(".")[-1].split("#")[0]
        entities.append(
            Unit(
                "function",
                short,
                qname,
                Span(path, start, start + 9),
                name,
                parameters=params,
            )
        )
    return ParsedFile(
        path=path,
        language="powerbuilder",
        lines=900,
        entities=tuple(entities),
        calls=calls,
    )


def call(caller: str, target: str, line: int, args: int | None) -> CallSite:
    return CallSite(caller, target, line, arg_count=args)


def run(*files: ParsedFile) -> ResolvedProject:
    return resolve(ParsedProject(root=".", files=files))


# n_list.of_add takes 1; its ancestor n_base.of_add takes 2 (pfc_n_cst_list.sru:923)
BASE = pb(
    "n_base.sru",
    "N_BASE",
    "NONVISUALOBJECT",
    [("N_BASE.OF_ADD", 10, ("string", "long"))],
)


def test_the_call_goes_to_the_version_whose_parameter_count_matches() -> None:
    f = pb(
        "w.srw",
        "W",
        "WINDOW",
        [
            ("W.OF_GET", 10, ("long", "integer")),
            ("W.OF_GET#2", 30, ("long", "integer", "dwbuffer", "boolean")),
            ("W.RUN", 50, ()),
        ],
        (call("W.RUN", "OF_GET", 51, 4),),
    )
    expect(
        one(run(f), "CALLS", "W.RUN", "OF_GET"),
        "exact",
        "own-member",
        "w.srw::W.OF_GET#2",
    )


def test_an_ancestor_version_is_found_when_the_own_one_does_not_fit() -> None:
    f = pb(
        "n_list.sru",
        "N_LIST",
        "N_BASE",
        [("N_LIST.OF_ADD", 10, ("string",)), ("N_LIST.RUN", 50, ())],
        (call("N_LIST.RUN", "OF_ADD", 51, 2),),
    )
    expect(
        one(run(f, BASE), "CALLS", "N_LIST.RUN", "OF_ADD"),
        "exact",
        "inherited-member",
        "n_base.sru::N_BASE.OF_ADD",
    )


def test_two_versions_with_the_same_count_are_not_guessed() -> None:
    """A date and a datetime version both take one argument (PFC #23)."""
    f = pb(
        "n_dt.sru",
        "N_DT",
        "NONVISUALOBJECT",
        [
            ("N_DT.OF_ISVALID", 10, ("datetime",)),
            ("N_DT.OF_ISVALID#2", 30, ("date",)),
            ("N_DT.RUN", 50, ()),
        ],
        (call("N_DT.RUN", "OF_ISVALID", 51, 1),),
    )
    expect(
        one(run(f), "CALLS", "N_DT.RUN", "OF_ISVALID"),
        "unresolved",
        "ambiguous-overload",
        candidates=("n_dt.sru::N_DT.OF_ISVALID", "n_dt.sru::N_DT.OF_ISVALID#2"),
    )


def test_an_override_with_the_same_parameters_wins_over_the_ancestor() -> None:
    f = pb(
        "n_list.sru",
        "N_LIST",
        "N_BASE",
        [("N_LIST.OF_ADD", 10, ("string", "long")), ("N_LIST.RUN", 50, ())],
        (call("N_LIST.RUN", "OF_ADD", 51, 2),),
    )
    expect(
        one(run(f, BASE), "CALLS", "N_LIST.RUN", "OF_ADD"),
        "exact",
        "own-member",
        "n_list.sru::N_LIST.OF_ADD",
    )


def test_no_version_with_that_count() -> None:
    f = pb(
        "n_list.sru",
        "N_LIST",
        "N_BASE",
        [("N_LIST.OF_ADD", 10, ("string",)), ("N_LIST.RUN", 50, ())],
        (call("N_LIST.RUN", "OF_ADD", 51, 5),),
    )
    edge = one(run(f, BASE), "CALLS", "N_LIST.RUN", "OF_ADD")
    expect(edge, "unresolved", "no-matching-overload")
    assert sorted(edge.candidates) == [
        "n_base.sru::N_BASE.OF_ADD",
        "n_list.sru::N_LIST.OF_ADD",
    ]


def test_an_unknown_argument_count_with_overloads_is_not_guessed() -> None:
    f = pb(
        "w.srw",
        "W",
        "WINDOW",
        [
            ("W.OF_GET", 10, ("long",)),
            ("W.OF_GET#2", 30, ("long", "string")),
            ("W.RUN", 50, ()),
        ],
        (call("W.RUN", "OF_GET", 51, None),),
    )
    expect(one(run(f), "CALLS", "W.RUN", "OF_GET"), "unresolved", "ambiguous-overload")


def test_versions_without_parameter_lists_are_overrides_nearest_first() -> None:
    """An event such as `create` is declared again at each level and has no
    parameter list; the nearest one is called, as before overloads existed."""
    base = pb("w_base.srw", "W_BASE", "WINDOW", [("W_BASE.CREATE", 10, None)])
    mid = pb("w_mid.srw", "W_MID", "W_BASE", [("W_MID.CREATE", 10, None)])
    top = pb(
        "w_top.srw",
        "W_TOP",
        "W_MID",
        [("W_TOP.RUN", 50, ())],
        (call("W_TOP.RUN", "CREATE", 51, None),),
    )
    expect(
        one(run(top, mid, base), "CALLS", "W_TOP.RUN", "CREATE"),
        "exact",
        "inherited-member",
        "w_mid.srw::W_MID.CREATE",
    )


def test_a_single_version_still_resolves_without_counts() -> None:
    """Facts from before argument counts existed keep their old result."""
    f = pb(
        "w.srw",
        "W",
        "WINDOW",
        [("W.OF_GET", 10, ("long",)), ("W.RUN", 50, ())],
        (call("W.RUN", "OF_GET", 51, None),),
    )
    expect(
        one(run(f), "CALLS", "W.RUN", "OF_GET"),
        "exact",
        "own-member",
        "w.srw::W.OF_GET",
    )


# f_setPlatform(invo_platform, TRUE) calls the function in f_setplatform.srf (#39)
def test_a_global_function_is_not_an_object_being_created() -> None:
    srf = pb(
        "f_set.srf",
        "F_SET",
        "FUNCTION_OBJECT",
        [("F_SET.F_SET", 5, ("powerobject", "boolean"))],
    )
    w = pb(
        "w.srw",
        "W",
        "WINDOW",
        [("W.RUN", 50, ())],
        (call("W.RUN", "F_SET", 51, 2), call("W.RUN", "F_SET", 52, 1)),
    )
    r = run(srf, w)
    right, wrong = sorted(
        (e for e in r.edges if e.kind == "CALLS"), key=lambda e: e.line
    )
    expect(right, "exact", "global-function", "f_set.srf::F_SET.F_SET")
    expect(wrong, "unresolved", "no-matching-overload")
