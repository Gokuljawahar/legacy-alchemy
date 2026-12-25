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
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from legacy_alchemy.core.model import DataOp, ValueBinding
from legacy_alchemy.graph.resolver.index import Index
from legacy_alchemy.graph.resolver.model import Resolution
from legacy_alchemy.graph.resolver.strategy import caller_node, variable_value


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
    dst_ref: str  # the store or data item as written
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


def resolve_accesses(index: Index) -> tuple[Access, ...]:
    out: list[Access] = []
    for path, f in index.files.items():
        if not f.data_accesses:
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
    return tuple(out)
