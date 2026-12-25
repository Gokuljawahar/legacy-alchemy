"""Data access: which store a statement reads or writes (ACCESSES edges).

Language-neutral: every parser reports `DataAccess` facts the same way.
A store is identified by (kind, schema, name), so there is nothing to search:

- a store written as a name or a literal (`FROM ACCOUNT`, `DATASET('ACCTDAT')`,
  `DataObject = "d_orders"`): exact [named-store]
- written as a data item (`DATASET(WS-FILE)`): the rule of
  `strategy.variable_value`; a single constant VALUE gives a heuristic
  [constant-variable], everything else is unresolved
- written as a record (`REWRITE ACCT-REC`): the file that declares it, exact
  [record-of-file]; heuristic when the source was not read completely, since
  the part that failed may declare the record again. Not declared, or under
  two files: unresolved [store-not-declared]
- not statically known: unresolved [dynamic-store]

A language with rules of its own for the names of stores (JCL symbols and
procedures) has a resolver that is a `StoreStrategy`. It also adds what only
shows when all languages are resolved: that the file one program writes is the
dataset another one reads, exact or heuristic [external-name].
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from legacy_alchemy.core.model import DataOp, ValueBinding
from legacy_alchemy.graph.resolver.index import Index
from legacy_alchemy.graph.resolver.model import Edge, Resolution
from legacy_alchemy.graph.resolver.strategy import caller_node, variable_value

#: The reason of an access that was found through the name of the store outside
#: the program. The same statement has another access, to the store it names.
EXTERNAL_NAME = "external-name"


@dataclass(frozen=True)
class StoreRef:
    kind: str
    name: str
    qualifier: str = ""


@dataclass(frozen=True)
class Access:
    """A resolved data access. `store` is None exactly when unresolved."""

    src_id: str
    store: StoreRef | None
    dst_ref: str  # the store or data item as written; for a dataset, its DD name
    op: DataOp
    line: int
    resolution: Resolution
    reason: str
    candidates: tuple[str, ...] = ()  # possible store names

    def __post_init__(self) -> None:
        if (self.resolution == "unresolved") != (self.store is None):
            raise ValueError(f"access {self.src_id}->{self.dst_ref}: store mismatch")

    def to_dict(self) -> dict[str, Any]:
        return {
            "src_id": self.src_id,
            "store": (
                {
                    "kind": self.store.kind,
                    "name": self.store.name,
                    "qualifier": self.store.qualifier,
                }
                if self.store
                else None
            ),
            "dst_ref": self.dst_ref,
            "op": self.op,
            "line": self.line,
            "resolution": self.resolution,
            "reason": self.reason,
            "candidates": list(self.candidates),
        }


@runtime_checkable
class StoreStrategy(Protocol):
    """A resolver that also finds the stores that its files name."""

    languages: tuple[str, ...]

    def accesses(
        self, index: Index, edges: Sequence[Edge], known: Sequence[Access]
    ) -> Sequence[Access]:
        """The accesses in its files, and those that its files add to the ones of
        other languages (*known*). *edges* are the edges of every language."""
        ...


def resolve_accesses(
    index: Index, edges: Sequence[Edge], strategies: Sequence[object]
) -> tuple[Access, ...]:
    own = [s for s in strategies if isinstance(s, StoreStrategy)]
    out = _named(index, frozenset(x for s in own for x in s.languages))
    for strategy in own:
        out.extend(strategy.accesses(index, edges, tuple(out)))
    return tuple(out)


def _named(index: Index, skip: frozenset[str]) -> list[Access]:
    out: list[Access] = []
    for path, f in index.files.items():
        if not f.data_accesses or f.language in skip:
            continue
        bindings: dict[str, list[ValueBinding]] = {}
        for b in f.bindings:
            bindings.setdefault(b.name, []).append(b)
        for a in f.data_accesses:
            src = caller_node(index, path, a.scope, a.line).node_id
            name, kind = a.store.name, a.store.kind
            qualifier = a.store.qualifier or ""
            if a.record is not None:
                store: StoreRef | None = None
                label: Resolution = "unresolved"
                why = "store-not-declared"
                if a.form == "name":
                    store = StoreRef(kind, name, qualifier)
                    label = "heuristic" if f.status == "partial" else "exact"
                    why = "record-of-file"
                out.append(Access(src, store, a.record, a.op, a.line, label, why))
            elif a.form in ("name", "literal"):
                out.append(
                    Access(
                        src,
                        StoreRef(kind, name, qualifier),
                        name,
                        a.op,
                        a.line,
                        "exact",
                        "named-store",
                    )
                )
            elif a.form == "variable":
                found = variable_value(bindings.get(name, []))
                if found.value is not None:
                    out.append(
                        Access(
                            src,
                            StoreRef(kind, found.value, qualifier),
                            name,
                            a.op,
                            a.line,
                            "heuristic",
                            found.reason,
                        )
                    )
                else:
                    out.append(
                        Access(
                            src,
                            None,
                            name,
                            a.op,
                            a.line,
                            "unresolved",
                            found.reason,
                            found.candidates,
                        )
                    )
            else:
                out.append(
                    Access(src, None, name, a.op, a.line, "unresolved", "dynamic-store")
                )
    return out
