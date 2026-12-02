"""What a name can resolve to, and how labels combine along a chain."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Literal

from legacy_alchemy.graph.resolver.model import Node, Resolution, weakest

_RANK = {"exact": 0, "heuristic": 1}


@dataclass(frozen=True)
class TNode:
    """A function, method or class defined in the project."""

    node: Node
    label: Resolution
    reason: str
    #: other project definitions the call may dispatch to (subclass overrides)
    candidates: tuple[str, ...] = ()


@dataclass(frozen=True)
class TModule:
    """A module in the project, or a namespace package directory (`path` is None)."""

    path: str | None
    package_dir: str | None  # directory, when the module is a package
    dotted: str
    label: Resolution
    reason: str


@dataclass(frozen=True)
class TExternal:
    """Something outside the project: standard library or an installed package."""

    dotted: str
    kind: Literal["stdlib", "third_party"]


@dataclass(frozen=True)
class TUnresolved:
    reason: str
    ref: str
    candidates: tuple[str, ...] = ()


Target = TNode | TModule | TExternal | TUnresolved


def fold(
    prev_label: Resolution, prev_reason: str, label: Resolution, reason: str
) -> tuple[Resolution, str]:
    """Combine one step of a chain with the steps before it.

    The result is as uncertain as the weakest step. When a step is weaker than
    everything before it, its reason explains the label. When all steps are
    exact, the last step's reason is the most specific one. Among equally
    heuristic steps the first cause is kept.
    """
    worst = weakest(prev_label, label)
    if _RANK[label] > _RANK[prev_label]:
        return worst, reason
    if _RANK[label] < _RANK[prev_label]:
        return worst, prev_reason
    return (worst, reason) if worst == "exact" else (worst, prev_reason)


def chain(prev: TNode | TModule, nxt: Target) -> Target:
    """`nxt` reached through `prev`: inherit the weaker label."""
    if isinstance(nxt, TNode | TModule):
        label, reason = fold(prev.label, prev.reason, nxt.label, nxt.reason)
        return replace(nxt, label=label, reason=reason)
    return nxt


def describe(t: Target) -> str:
    if isinstance(t, TNode):
        return t.node.node_id
    if isinstance(t, TModule):
        return t.path or t.dotted
    if isinstance(t, TExternal):
        return t.dotted
    return f"{t.reason}:{t.ref}"
