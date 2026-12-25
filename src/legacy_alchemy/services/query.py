"""Reads about code, answered from SQLite (R3.1), with source locations (R3.2).

    with open_query(legacy_dir) as q:
        (paycalc,) = q.find_units("PAYCALC", kinds=("program",))
        for c in q.callers(paycalc.node_id):
            print(c.unit.location, c.line, c.resolution)

Graph algorithms (paths, cycles, components, ordering) come from NetworkX.

The second half of the class answers the questions the older relate-backed
`CodeGraph` answered, with the same names and result shapes, for the CLI,
the MCP tools and the workflow. Python symbols keep their old file-relative names
there (`User`, not `models.User`). Call results also carry each edge's
`resolution`, so a heuristic edge is never shown as fact.

`cypher()` runs on the relate export, which is rebuilt from SQLite whenever
its generation is behind the index (cypher/relate_export.py).
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import networkx as nx

from legacy_alchemy.core.model import Diagnostic
from legacy_alchemy.cypher import relate_export
from legacy_alchemy.services.indexing import parse_problem
from legacy_alchemy.store import Store, open_store
from legacy_alchemy.store.models import EdgeRow, EntityRow, SourceFile

STATE_DB = "state.db"
_FILE_EDGE_KINDS = ("CALLS", "INCLUDES")
# Running one of these runs the units inside it. Using any other container (a
# class, a window) only may run a given member.
_RUNS_ITS_PARTS = frozenset({"program", "section"})
#: kinds that hold or declare something and run no code of their own
_NO_CODE = frozenset({"module", "object", "control", "file", "class", "package", "job"})
_WRITES = frozenset({"write", "update", "delete"})


class NoIndex(LookupError):
    """The project has not been analyzed into the store yet."""


@dataclass(frozen=True)
class UnitRef:
    node_id: str
    kind: str
    name: str
    qualified_name: str
    path: str
    start_line: int
    end_line: int

    @property
    def location(self) -> str:
        """`path:start-end`, how every answer cites code (R3.2)."""
        return f"{self.path}:{self.start_line}-{self.end_line}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "node_id": self.node_id,
            "kind": self.kind,
            "name": self.name,
            "qualified_name": self.qualified_name,
            "location": self.location,
        }


@dataclass(frozen=True)
class Link:
    """One edge seen from one end: the unit at the other end, where, how sure."""

    unit: UnitRef | None  # None: unresolved, `ref` is what the source wrote
    ref: str
    kind: str
    line: int
    resolution: str
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "unit": self.unit.to_dict() if self.unit else None,
            "ref": self.ref,
            "kind": self.kind,
            "line": self.line,
            "resolution": self.resolution,
            "reason": self.reason,
        }


@dataclass(frozen=True)
class Impact:
    """Who is affected if *target* changes: callers and includers, transitively.

    Changing a unit changes everything inside it, so callers of its members
    count. A caller of a program is affected by a change to any of its
    paragraphs.

    `certain` units reach the target through exact edges only. `likely` units
    need a heuristic edge, or use a class or object without naming the member
    that changed. `blind_spots` says what the graph cannot see: unresolved calls
    and includes anywhere in the project, and partially parsed files.
    """

    target: UnitRef
    certain: tuple[UnitRef, ...]
    likely: tuple[UnitRef, ...]
    blind_spots: tuple[str, ...]


@dataclass(frozen=True)
class CodePart:
    """The smallest unit that runs code: a paragraph, function, event or step.
    Or the code of a larger unit that is in none of its parts, of which only
    the calls and data accesses are known."""

    name: str
    path: str
    start_line: int
    end_line: int
    #: what the graph knows: "writes ACCTFILE", "reads RATES", "calls CALC-FEE"
    does: tuple[str, ...]
    #: the known lines, when the part is not one block
    only: tuple[int, ...] = ()

    @property
    def lines(self) -> str:
        """ "12-20", or "3-5,9" when the part is not one block."""
        if not self.only:
            return f"{self.start_line}-{self.end_line}"
        blocks: list[list[int]] = []
        for n in self.only:
            if blocks and n == blocks[-1][-1] + 1:
                blocks[-1].append(n)
            else:
                blocks.append([n])
        return ",".join(f"{b[0]}-{b[-1]}" if b[1:] else f"{b[0]}" for b in blocks)

    @property
    def location(self) -> str:
        return f"{self.path}:{self.lines}"

    def touches(self, start: int, end: int) -> bool:
        if self.only:
            return any(start <= n <= end for n in self.only)
        return start <= self.end_line and end >= self.start_line

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "location": self.location,
            "does": list(self.does),
        }


def _does(edges: Iterable[EdgeRow]) -> tuple[str, ...]:
    said = []
    for e in edges:
        if e.kind == "CALLS":
            said.append(f"calls {e.dst_ref}")
        else:
            verb = "writes" if e.op in _WRITES else "reads"
            said.append(f"{verb} {e.dst_store.name if e.dst_store else e.dst_ref}")
    return tuple(sorted(set(said), key=lambda s: (s[0] == "c", s[0] == "r", s)))


def _ref(e: EntityRow) -> UnitRef:
    return UnitRef(
        e.node_id, e.kind, e.name, e.qualified_name, e.path, e.start_line, e.end_line
    )


class QueryService:
    def __init__(
        self,
        store: Store,
        project_id: int,
        *,
        legacy_dir: Path | None = None,
        owns_store: bool = False,
    ) -> None:
        self._store = store
        self._owns_store = owns_store
        self._pid = project_id
        self._files: dict[str, SourceFile] = {
            f.path: f for f in store.files.for_project(project_id)
        }
        self._units: dict[str, EntityRow] = {}
        self._by_file: dict[str, list[EntityRow]] = {}
        for path, f in self._files.items():
            rows = store.entities.list_for_file(f.id)
            self._by_file[path] = rows
            for e in rows:
                self._units[e.node_id] = e
        self._edges: list[EdgeRow] = store.edges.for_project(project_id)
        self._fg: nx.DiGraph | None = None
        self._work_of: dict[str, list[EdgeRow]] | None = None
        self._legacy_dir = legacy_dir

    # -- lifecycle ------------------------------------------------------------

    def close(self) -> None:
        if self._owns_store:
            self._owns_store = False
            self._store.close()

    def __enter__(self) -> QueryService:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    # -- units ----------------------------------------------------------------

    def unit(self, node_id: str) -> UnitRef | None:
        e = self._units.get(node_id)
        return _ref(e) if e else None

    def find_units(
        self, text: str, kinds: Sequence[str] = (), limit: int = 20
    ) -> list[UnitRef]:
        """Units whose name or qualified name contains *text*; exact names first."""
        return [
            _ref(e)
            for e in self._store.entities.find(
                self._pid, text, kinds=kinds, limit=limit
            )
        ]

    def _link(self, e: EdgeRow, other: str | None) -> Link:
        unit = self.unit(other) if other else None
        return Link(unit, e.dst_ref, e.kind, e.line, e.resolution, e.reason)

    def callers(self, node_id: str) -> list[Link]:
        """Units that call *node_id*, with the line of each call."""
        out = [
            self._link(e, e.src_node_id)
            for e in self._edges
            if e.kind == "CALLS" and e.dst_node_id == node_id
        ]
        return sorted(out, key=lambda c: (c.unit.node_id if c.unit else "", c.line))

    def callees(self, node_id: str) -> list[Link]:
        """What *node_id* calls, resolved or not, in source order."""
        out = [
            self._link(e, e.dst_node_id)
            for e in self._edges
            if e.kind == "CALLS" and e.src_node_id == node_id
        ]
        return sorted(out, key=lambda c: (c.line, c.ref))

    def _contained(self) -> Iterator[tuple[EntityRow, EntityRow]]:
        """(container, unit directly inside it), leaving out whole modules."""
        by_id = {e.id: e for e in self._units.values()}
        for e in self._units.values():
            parent = by_id.get(e.parent_id) if e.parent_id is not None else None
            if parent is not None and parent.kind != "module":
                yield parent, e

    def _call_graph(self, labels: Sequence[str]) -> nx.DiGraph:
        """Calls and includes with these labels, plus container -> member steps:
        a call names the program, but its own calls are in its paragraphs."""
        g: nx.DiGraph = nx.DiGraph()
        for parent, member in self._contained():
            if parent.kind in _RUNS_ITS_PARTS or "heuristic" in labels:
                g.add_edge(parent.node_id, member.node_id)
        for e in self._edges:
            if (
                e.kind in _FILE_EDGE_KINDS
                and e.dst_node_id is not None
                and e.resolution in labels
            ):
                g.add_edge(e.src_node_id, e.dst_node_id)
        return g

    def path(self, src: str, dst: str) -> list[UnitRef] | None:
        """Shortest chain of calls or includes from *src* to *dst*, or None.

        A step can also go from a unit to one inside it (program to paragraph).
        Exact and heuristic edges are both used; check each call's resolution
        with `callees()` before relying on the chain.
        """
        g = self._call_graph(("exact", "heuristic"))
        if src not in g or dst not in g:
            return None
        try:
            ids = nx.shortest_path(g, src, dst)
        except nx.NetworkXNoPath:
            return None
        return [u for i in ids if (u := self.unit(i)) is not None]

    def impact(self, node_id: str) -> Impact:
        target = self.unit(node_id)
        if target is None:
            raise KeyError(node_id)
        exact = self._call_graph(("exact",))
        anything = self._call_graph(("exact", "heuristic"))

        inside: nx.DiGraph = nx.DiGraph()
        inside.add_node(node_id)
        inside.add_edges_from((p.node_id, m.node_id) for p, m in self._contained())
        changed = {node_id} | nx.descendants(inside, node_id)
        around = nx.ancestors(inside, node_id)  # holds the target, not affected by it

        def upstream(g: nx.DiGraph) -> set[str]:
            found: set[str] = set()
            for n in changed:
                if n in g:
                    found |= nx.ancestors(g, n)
            return found.difference(changed, around)

        certain = upstream(exact)
        likely = upstream(anything) - certain
        partial = sorted(
            p for p, f in self._files.items() if f.parse_status != "parsed"
        )
        blind: list[str] = []
        for kind, noun in (("CALLS", "calls"), ("INCLUDES", "includes")):
            unresolved = sum(
                1
                for e in self._edges
                if e.kind == kind and e.resolution == "unresolved"
            )
            if unresolved:
                blind.append(f"{unresolved} {noun} in the project are unresolved")
        if partial:
            blind.append(
                f"{len(partial)} files are not fully parsed: " + ", ".join(partial[:5])
            )

        def refs(ids: set[str]) -> tuple[UnitRef, ...]:
            return tuple(sorted((u for i in ids if (u := self.unit(i))), key=_order))

        return Impact(target, refs(certain), refs(likely), tuple(blind))

    def _work(self) -> dict[str, list[EdgeRow]]:
        """Calls and data accesses by the unit they are in."""
        if self._work_of is None:
            self._work_of = {}
            for e in self._edges:
                if e.kind in ("CALLS", "ACCESSES"):
                    self._work_of.setdefault(e.src_node_id, []).append(e)
        return self._work_of

    def code_parts(self, path: str) -> list[CodePart]:
        """The parts of a file that run code, in source order."""
        units = self._by_file.get(path, [])
        parents = {e.parent_id for e in units if e.kind not in _NO_CODE}
        out = []
        for e in units:
            work = self._work().get(e.node_id, [])
            if e.id not in parents and e.kind not in _NO_CODE:
                part = (e.qualified_name, path, e.start_line, e.end_line, _does(work))
                out.append(CodePart(*part))
                continue
            inner = [(u.start_line, u.end_line) for u in units if u.parent_id == e.id]
            own = [
                x
                for x in work
                # a control names its DataWindow: a declaration, not code
                if (x.kind == "CALLS" or e.kind not in _NO_CODE)
                and not any(a <= x.line <= b for a, b in inner)
            ]
            if own:
                lines = tuple(sorted({x.line for x in own}))
                name = f"{e.qualified_name} (outside its parts)"
                out.append(
                    CodePart(name, path, lines[0], lines[-1], _does(own), only=lines)
                )
        return sorted(out, key=lambda p: (p.start_line, p.end_line))

    # -- files ----------------------------------------------------------------

    def file_graph(self) -> nx.DiGraph:
        """Files as nodes; an edge a -> b when a depends on b.

        A dependency is a resolved call or include into another file (COBOL CALL
        and COPY, PowerBuilder Open).
        """
        if self._fg is not None:
            return self._fg
        g: nx.DiGraph = nx.DiGraph()
        g.add_nodes_from(sorted(self._files))
        for e in self._edges:
            if e.kind not in _FILE_EDGE_KINDS or e.dst_node_id is None:
                continue
            if e.resolution == "unresolved":
                continue
            a, b = self._units.get(e.src_node_id), self._units.get(e.dst_node_id)
            if a and b and a.path != b.path:
                g.add_edge(a.path, b.path)
        self._fg = g
        return g

    def includes_of(self, relative_path: str) -> list[str]:
        """Files *relative_path* includes (COBOL COPY), resolved, sorted."""
        out: set[str] = set()
        for e in self._edges:
            if e.kind != "INCLUDES" or e.dst_node_id is None:
                continue
            a, b = self._units.get(e.src_node_id), self._units.get(e.dst_node_id)
            if a and b and a.path == relative_path and b.path != relative_path:
                out.add(b.path)
        return sorted(out)

    @property
    def project_id(self) -> int:
        return self._pid

    @property
    def store(self) -> Store:
        return self._store

    @property
    def source_root(self) -> Path:
        """The folder the index's paths are relative to."""
        project = self._store.projects.get(self._pid)
        if project is None:
            raise NoIndex("the project is not in the index")
        return Path(project.source_root or project.root_path)

    def dependency_order(self, paths: Sequence[str]) -> list[str]:
        """*paths* with each file's dependencies first; a cycle is one block,
        sorted by path. Deterministic."""
        wanted = set(paths)
        g = self.file_graph().subgraph(wanted).reverse(copy=True)
        g.add_nodes_from(wanted)
        blocks = nx.condensation(g)
        members = blocks.graph["mapping"]
        groups: dict[int, list[str]] = {}
        for p, b in members.items():
            groups.setdefault(b, []).append(p)
        order: list[str] = []
        for b in nx.lexicographical_topological_sort(
            blocks, key=lambda b: min(groups[b])
        ):
            order.extend(sorted(groups[b]))
        return order

    # -- the CodeGraph questions ----------------------------------------------

    def _module(self, path: str) -> EntityRow | None:
        for e in self._by_file.get(path, []):
            if e.kind == "module":
                return e
        return None

    def _local(self, e: EntityRow) -> str:
        """Name within its file: `User` for `models.User` in models.py."""
        module = self._module(e.path)
        if module is not None:
            prefix = module.qualified_name + "."
            if e.qualified_name.startswith(prefix):
                return e.qualified_name[len(prefix) :]
        return e.qualified_name

    def _symbols(self, path: str) -> list[EntityRow]:
        rows = [e for e in self._by_file.get(path, []) if e.kind != "module"]
        return sorted(rows, key=lambda e: (e.start_line, e.id))

    def _node_for(self, path: str, qualname: str | None) -> EntityRow | None:
        if qualname is None:
            return self._module(path)
        for e in self._symbols(path):
            if self._local(e) == qualname:
                return e
        return None

    def _meta(self, f: SourceFile) -> dict[str, Any]:
        return {
            "relative_path": f.path,
            "language": f.language,
            "lines": f.lines,
            "sha256": f.sha256,
            "size_bytes": f.size_bytes,
            "symbols": self.symbols_of(f.path),
            "parse_error": next(
                (
                    str(d.get("message", ""))
                    for d in f.diagnostics
                    if d.get("severity", "error") == "error"
                ),
                "",
            ),
            "parse_status": f.parse_status,
        }

    def partial_files(self) -> dict[str, str]:
        """Files not fully parsed -> why. Their units are unknown, not absent."""
        out = {}
        for path, f in sorted(self._files.items()):
            why = parse_problem([Diagnostic.from_dict(d) for d in f.diagnostics])
            if why:
                out[path] = why
        return out

    def all_files(self) -> list[dict[str, Any]]:
        return [self._meta(f) for _, f in sorted(self._files.items())]

    def file_meta(self, relative_path: str) -> dict[str, Any] | None:
        f = self._files.get(relative_path)
        return self._meta(f) if f else None

    def files_by_language(self, language: str) -> list[dict[str, Any]]:
        return [
            {"relative_path": p, "language": f.language, "lines": f.lines}
            for p, f in sorted(self._files.items())
            if f.language == language
        ]

    def dependencies_of(self, relative_path: str) -> list[str]:
        g = self.file_graph()
        return sorted(g.successors(relative_path)) if relative_path in g else []

    def dependents_of(self, relative_path: str) -> list[str]:
        g = self.file_graph()
        return sorted(g.predecessors(relative_path)) if relative_path in g else []

    def hub_files(self, top_n: int = 10) -> list[tuple[str, int]]:
        g = self.file_graph()
        ranked = sorted(
            ((p, int(g.in_degree(p))) for p in g if g.in_degree(p) > 0),
            key=lambda t: (-t[1], t[0]),
        )
        return ranked[:top_n]

    def connected_components(self) -> list[list[str]]:
        comps = [sorted(c) for c in nx.weakly_connected_components(self.file_graph())]
        return sorted(comps, key=lambda c: c[0])

    def files_in_component(self, relative_path: str) -> list[str]:
        for component in self.connected_components():
            if relative_path in component:
                return component
        return [relative_path]

    def stats(self) -> dict[str, Any]:
        calls = [e for e in self._edges if e.kind == "CALLS"]
        resolved = [e for e in calls if e.dst_node_id is not None]
        langs: dict[str, int] = {}
        for f in self._files.values():
            langs[f.language] = langs.get(f.language, 0) + 1
        g = self.file_graph()
        return {
            "files": len(self._files),
            "symbols": sum(1 for e in self._units.values() if e.kind != "module"),
            "calls": len({(e.src_node_id, e.dst_node_id) for e in resolved}),
            "calls_seen": len(calls),
            "calls_resolved": len(resolved),
            "dependencies": g.number_of_edges(),
            "languages": dict(sorted(langs.items())),
            "total_lines": sum(f.lines for f in self._files.values()),
            "components": nx.number_weakly_connected_components(g) if len(g) else 0,
        }

    def files_touching(self, keyword: str) -> list[dict[str, Any]]:
        kw = keyword.lower()
        out = []
        for path in sorted(self._files):
            f = self._files[path]
            for e in self._symbols(path):
                if kw in e.name.lower():
                    out.append(
                        {
                            "path": path,
                            "language": f.language,
                            "lines": f.lines,
                            "symbol": e.name,
                            "qualname": self._local(e),
                            "kind": e.kind,
                            "start_line": e.start_line,
                            "end_line": e.end_line,
                        }
                    )
        return out

    def symbols_of(self, relative_path: str) -> list[str]:
        return [self._local(e) for e in self._symbols(relative_path)]

    def symbol_details(self, relative_path: str) -> list[dict[str, Any]]:
        return [
            {
                "qualname": self._local(e),
                "kind": e.kind,
                "start_line": e.start_line,
                "end_line": e.end_line,
            }
            for e in self._symbols(relative_path)
        ]

    def _grouped(self, edges: list[tuple[EntityRow, EdgeRow]]) -> list[dict[str, Any]]:
        grouped: dict[tuple[str, str | None, str], list[int]] = {}
        for other, e in edges:
            q = None if other.kind == "module" else self._local(other)
            grouped.setdefault((other.path, q, e.resolution), []).append(e.line)
        return [
            {"path": p, "qualname": q, "lines": sorted(set(lines)), "resolution": r}
            for (p, q, r), lines in sorted(
                grouped.items(), key=lambda kv: (kv[0][0], kv[0][1] or "", kv[0][2])
            )
        ]

    def callees_of(
        self, relative_path: str, qualname: str | None = None
    ) -> list[dict[str, Any]]:
        node = self._node_for(relative_path, qualname)
        if node is None:
            return []
        found = [
            (self._units[e.dst_node_id], e)
            for e in self._edges
            if e.kind == "CALLS"
            and e.src_node_id == node.node_id
            and e.dst_node_id in self._units
        ]
        return self._grouped(found)

    def callers_of(self, relative_path: str, qualname: str) -> list[dict[str, Any]]:
        node = self._node_for(relative_path, qualname)
        if node is None:
            return []
        found = [
            (self._units[e.src_node_id], e)
            for e in self._edges
            if e.kind == "CALLS"
            and e.dst_node_id == node.node_id
            and e.src_node_id in self._units
        ]
        return self._grouped(found)

    def graph_rows(self) -> dict[str, list[dict[str, Any]]]:
        """The index in the shape of the Cypher export (cypher/relate_export.py)."""
        files = []
        for meta in self.all_files():
            row = {k: meta[k] for k in meta if k not in ("symbols", "relative_path")}
            files.append({"path": meta["relative_path"], **row})
        symbols = [
            {
                "id": f"{e.path}::{self._local(e)}",
                "path": e.path,
                "name": e.name,
                "qualname": self._local(e),
                "kind": e.kind,
                "start_line": e.start_line,
                "end_line": e.end_line,
            }
            for path in sorted(self._files)
            for e in self._symbols(path)
        ]
        includes: set[tuple[str, str]] = set()
        grouped: dict[tuple[str, str, str, bool], list[int]] = {}
        calls_total = calls_resolved = 0
        for e in self._edges:
            src = self._units.get(e.src_node_id)
            dst = self._units.get(e.dst_node_id) if e.dst_node_id else None
            if e.kind == "INCLUDES" and src and dst and src.path != dst.path:
                includes.add((src.path, dst.path))
            if e.kind != "CALLS":
                continue
            calls_total += 1
            if src is None or dst is None or dst.kind == "module":
                continue
            calls_resolved += 1
            module_call = src.kind == "module"
            key_src = src.path if module_call else f"{src.path}::{self._local(src)}"
            key = (
                key_src,
                f"{dst.path}::{self._local(dst)}",
                e.resolution,
                module_call,
            )
            grouped.setdefault(key, []).append(e.line)
        calls: list[dict[str, Any]] = []
        module_calls: list[dict[str, Any]] = []
        for (s, d, r, module_call), lines in sorted(grouped.items()):
            row = {
                "src": s,
                "dst": d,
                "resolution": r,
                "lines": sorted(set(lines)),
                "count": len(lines),
            }
            (module_calls if module_call else calls).append(row)
        return {
            "files": files,
            "symbols": symbols,
            "includes": [{"src": a, "dst": b} for a, b in sorted(includes)],
            "calls": calls,
            "module_calls": module_calls,
            "meta": [{"calls_total": calls_total, "calls_resolved": calls_resolved}],
        }

    def cypher(
        self, statement: str, params: dict[str, Any] | None = None
    ) -> list[dict[str, Any]]:
        """Read-only Cypher on the relate export, rebuilt first if it is behind."""
        if self._legacy_dir is None:
            raise NoIndex("Cypher needs the project's .legacy-alchemy folder")
        path = self._legacy_dir / relate_export.GRAPH_FILE
        generation = self._store.graph_state.generation(self._pid)
        if relate_export.generation_of(path) != generation:
            relate_export.build(path, self.graph_rows(), generation)
        return relate_export.run(path, statement, params or {})


def _order(u: UnitRef) -> tuple[str, int, str]:
    return (u.path, u.start_line, u.node_id)


def load_query(legacy_dir: Path) -> QueryService:
    """A query service for the project in *legacy_dir*; `close()` releases it."""
    db = legacy_dir / STATE_DB
    if not db.exists():
        raise NoIndex(f"{db} does not exist; run `legacy-alchemy analyze` first")
    store = open_store(db)
    try:
        project = store.projects.get_by_root(str(legacy_dir.parent.resolve()))
        if project is None:
            raise NoIndex("the project has not been analyzed yet")
        return QueryService(store, project.id, legacy_dir=legacy_dir, owns_store=True)
    except BaseException:
        store.close()
        raise


@contextmanager
def open_query(legacy_dir: Path) -> Iterator[QueryService]:
    """`load_query` as a context manager."""
    q = load_query(legacy_dir)
    try:
        yield q
    finally:
        q.close()
