"""Data access resolution: ACCESSES edges to data stores (task 9)."""

from __future__ import annotations

from legacy_alchemy.core.model import (
    DataAccess,
    DataStore,
    ParsedFile,
    ParsedProject,
    Span,
    Unit,
    ValueBinding,
)
from legacy_alchemy.graph.resolver import Access, StoreRef, resolve

PATH = "a.cbl"


def run(
    accesses: tuple[DataAccess, ...], bindings: tuple[ValueBinding, ...] = ()
) -> tuple[Access, ...]:
    f = ParsedFile(
        path=PATH,
        language="cobol",
        lines=50,
        entities=(
            Unit("module", "a", PATH, Span(PATH, 1, 50), None),
            Unit("program", "A", "A", Span(PATH, 1, 50), PATH),
            Unit("paragraph", "P", "A.P", Span(PATH, 10, 40), "A"),
        ),
        data_accesses=accesses,
        bindings=bindings,
    )
    return resolve(ParsedProject(root=".", files=(f,))).accesses


def read(name: str, form: str = "name", qualifier: str | None = None) -> DataAccess:
    return DataAccess(
        "A.P",
        DataStore("table" if form == "name" else "file", name, qualifier),
        "read",
        12,
        form=form,  # type: ignore[arg-type]
    )


def test_named_store_is_exact_and_keeps_its_schema() -> None:
    (a,) = run((read("ACCOUNT", qualifier="PROD"),))
    assert (a.src_id, a.store, a.op, a.resolution, a.reason) == (
        "a.cbl::A.P",
        StoreRef("table", "ACCOUNT", "PROD"),
        "read",
        "exact",
        "named-store",
    )


def test_literal_store_is_exact() -> None:
    (a,) = run((read("ACCTDAT", form="literal"),))
    assert (a.store, a.resolution) == (StoreRef("file", "ACCTDAT"), "exact")


def test_store_through_a_constant_variable_is_a_heuristic() -> None:
    (a,) = run(
        (read("WS-FILE", form="variable"),),
        (ValueBinding("A", "WS-FILE", "ACCTDAT", 5, True),),
    )
    assert (a.store, a.dst_ref, a.resolution, a.reason) == (
        StoreRef("file", "ACCTDAT"),
        "WS-FILE",
        "heuristic",
        "constant-variable",
    )


def test_store_through_a_reassigned_variable_is_not_guessed() -> None:
    (a,) = run(
        (read("WS-FILE", form="variable"),),
        (
            ValueBinding("A", "WS-FILE", "ACCTDAT", 5, True),
            ValueBinding("A.P", "WS-FILE", "CARDDAT", 11, False),
        ),
    )
    assert (a.store, a.resolution, a.reason, a.candidates) == (
        None,
        "unresolved",
        "variable-several-values",
        ("ACCTDAT", "CARDDAT"),
    )


def test_store_through_an_unknown_variable() -> None:
    (a,) = run((read("WS-FILE", form="variable"),))
    assert (a.store, a.reason) == (None, "variable-value-unknown")


def test_dynamic_store_is_unresolved() -> None:
    (a,) = run((read("<dynamic>", form="dynamic"),))
    assert (a.store, a.resolution, a.reason) == (None, "unresolved", "dynamic-store")


def test_accesses_appear_in_to_dict_only_when_present() -> None:
    f = ParsedFile(path="m.py", language="python", lines=1)
    assert "accesses" not in resolve(ParsedProject(".", (f,))).to_dict()
