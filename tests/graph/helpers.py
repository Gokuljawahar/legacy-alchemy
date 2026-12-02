"""Helpers for resolver tests: build a tree on disk, parse it, resolve it."""

from __future__ import annotations

from pathlib import Path

from legacy_alchemy.graph.resolver import Edge, ResolvedProject, resolve
from legacy_alchemy.parsers.project import parse_project


def resolve_tree(root: Path, files: dict[str, str]) -> ResolvedProject:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return resolve(parse_project(root))


def edges_from(
    r: ResolvedProject, kind: str, src: str, ref: str | None = None
) -> list[Edge]:
    """Edges of *kind* whose source node id equals or ends with *src*.

    `src` is matched against the node id (`a.py::a.run`), so tests can write
    the short qualified form (`a.run`) or the full id.
    """
    out = []
    for e in r.edges:
        if e.kind != kind:
            continue
        if not (e.src_id == src or e.src_id.endswith("::" + src)):
            continue
        if ref is not None and e.dst_ref != ref:
            continue
        out.append(e)
    return out


def one(r: ResolvedProject, kind: str, src: str, ref: str | None = None) -> Edge:
    found = edges_from(r, kind, src, ref)
    assert len(found) == 1, (kind, src, ref, [(e.src_id, e.dst_ref) for e in found])
    return found[0]


def call(r: ResolvedProject, src: str, ref: str) -> Edge:
    return one(r, "CALLS", src, ref)


def expect(
    e: Edge,
    resolution: str,
    reason: str,
    dst: str | None = None,
    candidates: tuple[str, ...] | None = None,
) -> None:
    """Assert the label, the reason and, where given, the target and candidates."""
    actual = (e.resolution, e.reason)
    assert actual == (resolution, reason), (e.src_id, e.dst_ref, actual, e.dst_id)
    if resolution == "unresolved":
        assert e.dst_id is None, e
    if dst is not None:
        assert e.dst_id == dst, (e.src_id, e.dst_ref, e.dst_id)
    if candidates is not None:
        assert tuple(sorted(e.candidates)) == tuple(sorted(candidates)), e.candidates
