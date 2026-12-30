"""JCL strategy: the program and the procedure each step runs, and the datasets
it gives them. The rules are those of IBM's "z/OS MVS JCL Reference".

EXEC PGM=X (scope "program") runs the COBOL program whose PROGRAM-ID is X.
- one: exact [program-call]; several: unresolved [ambiguous-program];
  none: unresolved [program-not-in-project] (system utilities such as
  IEFBR14 and SORT are never in the project), or [partial-module] when some
  COBOL file did not parse fully

EXEC PROC=X and EXEC X (scope "any") run the procedure X: an in-stream PROC in
the same job wins, as it does for the system; otherwise a cataloged procedure
anywhere in the project. That is a file named X. The name on its PROC statement
does not count, and it may have no such statement.
- one: exact [procedure]; several in the project: unresolved
  [ambiguous-procedure] (the JCLLIB search order decides, which the project
  does not state); none: unresolved [procedure-not-in-project]

//NAME DD DSN=X gives the step the dataset X: exact [named-store].
- the symbols in `&HLQ..X` have the value from the EXEC statement that calls the
  procedure, else from its PROC statement, else from the last SET above: exact
  [symbol-value]. The defaults of a procedure that no job here calls are only
  likely: heuristic [symbol-default]. Without a value that is certain, and for
  `*.STEP.NAME`: unresolved [variable-value-unknown]
- `&&X` is a temporary dataset: another one in every job
- a job changes the DD statements of a procedure it calls (`//STEP.NAME DD`);
  without STEP, those of the step changed last, at first of the first step
- not read: what an INCLUDE member holds (the parser records its name), and
  what DDNAME= and `*.STEP.NAME` refer to

A program knows a dataset by the name of the DD statement: the COBOL file with
`ASSIGN TO NAME` is the dataset of //NAME in the step that runs the program, or
that runs a program which calls it [external-name]. It is as sure as the least
certain of these connections.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import replace
from itertools import groupby, zip_longest
from pathlib import PurePosixPath

from legacy_alchemy.core.model import DataAccess, ValueBinding
from legacy_alchemy.graph.resolver.data import EXTERNAL_NAME, Access, StoreRef
from legacy_alchemy.graph.resolver.index import Index
from legacy_alchemy.graph.resolver.model import Edge, Node, Resolution, weakest
from legacy_alchemy.graph.resolver.strategy import (
    StrategyResult,
    ancestor_of_kind,
    caller_node,
    edge,
    files_of,
)

_RUNS_PROGRAMS = frozenset({"cobol"})
#: `&HLQ.`; the period ends the name. `&&X` is no symbol
_SYMBOL = re.compile(r"(?<!&)&([A-Z0-9@#$]+)\.?")
#: a DD statement with one of these has no dataset. Any other word leaves the
#: dataset of the statement it changes as it is
_NO_DATASET = frozenset({"DUMMY", "*", "DATA", "SYSOUT", "PATH", "SUBSYS"})


def _ids(nodes: list[Node]) -> tuple[str, ...]:
    return tuple(sorted(n.node_id for n in nodes))


class Resolver:
    languages: tuple[str, ...] = ()  # set by legacy_alchemy.languages

    def resolve(self, index: Index) -> StrategyResult:
        programs: dict[str, list[Node]] = {}
        first: dict[str, dict[str, Node]] = {}  # by file: of each kind the first
        for node in index.nodes:
            parent = index.parent(node)
            if parent is None or parent.kind != "module":
                continue
            first.setdefault(node.path, {}).setdefault(node.kind, node)
            language = index.files[node.path].language
            if language in _RUNS_PROGRAMS and node.kind == "program":
                programs.setdefault(node.entity.name, []).append(node)
        cataloged: dict[str, list[Node]] = {}
        for path in files_of(index, self):
            units = first.get(path, {})
            if "procedure" in units or "step" in units:
                cataloged.setdefault(PurePosixPath(path).stem.upper(), []).append(
                    units.get("procedure", index.module_of[path])
                )
        partial = any(
            f.language in _RUNS_PROGRAMS and f.status == "partial"
            for f in index.files.values()
        )

        edges: list[Edge] = []
        for path in files_of(index, self):
            for call in index.files[path].calls:
                src = caller_node(index, path, call.caller, call.line)
                text, line = call.callee_text, call.line
                if call.scope == "program":
                    found = programs.get(text, [])
                    if len(found) == 1:
                        e = edge(
                            "CALLS", src, text, line, found[0], "exact", "program-call"
                        )
                    elif found:
                        e = edge(
                            "CALLS",
                            src,
                            text,
                            line,
                            None,
                            "unresolved",
                            "ambiguous-program",
                            _ids(found),
                        )
                    else:
                        reason = (
                            "partial-module" if partial else "program-not-in-project"
                        )
                        e = edge("CALLS", src, text, line, None, "unresolved", reason)
                else:
                    around = ancestor_of_kind(index, src, frozenset({"job"}))
                    here = index.named_children(around, text) if around else []
                    here = [n for n in here if n.kind == "procedure"]
                    pick = here or cataloged.get(text, [])
                    if len(pick) == 1:
                        e = edge(
                            "CALLS", src, text, line, pick[0], "exact", "procedure"
                        )
                    elif pick:
                        e = edge(
                            "CALLS",
                            src,
                            text,
                            line,
                            None,
                            "unresolved",
                            "ambiguous-procedure",
                            _ids(pick),
                        )
                    else:
                        e = edge(
                            "CALLS",
                            src,
                            text,
                            line,
                            None,
                            "unresolved",
                            "procedure-not-in-project",
                        )
                edges.append(e)
        return StrategyResult(tuple(edges))

    def accesses(
        self, index: Index, edges: Sequence[Edge], known: Sequence[Access]
    ) -> Sequence[Access]:
        return _Datasets(index, files_of(index, self), edges, known).found()


_Symbols = Mapping[str, str | None]  # None: not known
#: By DD name: the dataset, or the word that says what it is instead. Several
#: are read one after the other
_Given = dict[str, list[Access | str]]


def _fill(text: str | None, symbols: _Symbols) -> str | None:
    """*text* with the values of its symbols; None when one is not known."""
    if text is None or any(symbols.get(x) is None for x in _SYMBOL.findall(text)):
        return None
    return _SYMBOL.sub(lambda m: symbols[m[1]] or "", text)


def _datasets(given: Iterable[Access | str]) -> Iterator[Access]:
    for dd in given:
        if dd == "DUMMY":  # nothing after it is read
            return
        if isinstance(dd, Access):
            yield dd


class _Datasets:
    """Follows every job through its steps and the procedures they call."""

    def __init__(
        self,
        index: Index,
        paths: Iterable[str],
        edges: Sequence[Edge],
        known: Sequence[Access],
    ) -> None:
        self._index = index
        self._found: dict[tuple[object, ...], Access] = {}
        self._units: list[Node] = []  # files, jobs and procedures
        self._walked: set[str] = set()
        self._reached: dict[str, dict[str, Resolution]] = {}
        # by the id of the unit, the step or the program
        self._steps: defaultdict[str, list[Node]] = defaultdict(list)
        self._dds: defaultdict[str, list[DataAccess]] = defaultdict(list)
        self._sets: defaultdict[str, list[ValueBinding]] = defaultdict(list)
        self._starts: defaultdict[str, list[ValueBinding]] = defaultdict(list)
        self._runs: defaultdict[str, list[tuple[Node, Resolution]]] = defaultdict(list)
        self._calls: defaultdict[str, list[tuple[str, Resolution]]] = defaultdict(list)
        self._files: defaultdict[str, list[tuple[str, Access]]] = defaultdict(list)

        own = frozenset(paths)
        for node in index.nodes:
            if node.path in own and node.kind == "step" and node.parent_id:
                self._steps[node.parent_id].append(node)
            elif node.path in own:
                self._units.append(node)
        for path in paths:
            for a in index.files[path].data_accesses:
                step = caller_node(index, path, a.scope, a.line)
                self._dds[step.node_id].append(a)
            for b in index.files[path].bindings:
                node = caller_node(index, path, b.scope, b.line)
                if b.initial:  # on the PROC or EXEC statement
                    self._starts[node.node_id].append(b)
                else:
                    unit = index.parent(node) if node.kind == "step" else node
                    self._sets[(unit or node).node_id].append(b)
        for e in edges:
            if e.kind == "CALLS" and e.dst_id is not None:
                target = index.by_id[e.dst_id]
                self._runs[e.src_id].append((target, e.resolution))
                caller, called = self._program(e.src_id), self._program(e.dst_id)
                if caller and called and caller != called:
                    self._calls[caller].append((called, e.resolution))
        for use in known:
            if use.store is not None and use.store.kind == "file":
                where = (index.by_id[use.src_id].path, use.store.qualifier)
                names = {
                    file.entity.external
                    for unit in index.by_qname.get(where, ())
                    for file in index.named_children(unit, use.store.name)
                }
                if len(names) == 1 and (name := names.pop()):
                    self._files[self._program(use.src_id)].append((name, use))

    def _program(self, node_id: str) -> str:
        """The outermost program around a unit, "" if there is none."""
        found, node = "", self._index.by_id.get(node_id)
        while node is not None:
            found = node.node_id if node.kind == "program" else found
            node = self._index.parent(node)
        return found

    def found(self) -> Sequence[Access]:
        called = {n.node_id for runs in self._runs.values() for n, _ in runs}
        for unit in self._units:
            if unit.kind != "procedure" and unit.node_id not in called:
                self._walk(unit, {}, {}, unit)
        for unit in sorted(self._units, key=lambda n: n.node_id in called):
            if unit.node_id not in self._walked:
                symbols = {
                    b.name: _fill(b.value, {}) for b in self._starts[unit.node_id]
                }
                self._walk(unit, symbols, {}, None)
        return tuple(self._found.values())

    def _walk(
        self,
        unit: Node,
        symbols: _Symbols,
        changes: dict[str, _Given],
        job: Node | None,
        around: tuple[str, ...] = (),
    ) -> None:
        """Every step of a job or procedure. *symbols* are those where it begins,
        *changes* what its caller says about the DD statements of each step. *job*
        is None when no job is known to call the procedure."""
        self._walked.add(unit.node_id)
        for step in (unit, *self._steps[unit.node_id]):
            runs = self._runs[step.node_id]
            procedure = next((n for n, _ in runs if n.kind != "program"), None)
            outside = self._symbols(unit, step.entity.span.start_line, symbols)
            starts = self._starts[procedure.node_id] if procedure else []
            starts = starts + self._starts[step.node_id] if step is not unit else []
            inside = {b.name: _fill(b.value, outside) for b in starts}

            given = self._given(unit, step, symbols, inside, job)
            for name, dds in changes.pop(step.entity.name, {}).items():
                old = given.get(name, [])
                given[name] = [
                    o if isinstance(n, str) and n not in _NO_DATASET else n
                    for n, o in zip_longest(dds, old, fillvalue="DD")
                ]
            for dds in given.values():
                for dataset in _datasets(dds):
                    self._keep(dataset)
            for target, sure in runs:
                if target.kind == "program":
                    self._give(given, target.node_id, sure)
            if procedure and procedure.node_id not in around:
                self._walk(
                    procedure,
                    outside | inside,
                    self._by_step(given, procedure),
                    job,
                    (*around, procedure.node_id),
                )

    def _symbols(
        self, unit: Node, line: int, symbols: _Symbols
    ) -> dict[str, str | None]:
        """*symbols*, and what the SET statements above *line* add."""
        now = dict(symbols)
        above = [b for b in self._sets[unit.node_id] if b.line < line]
        for _, together in groupby(above, key=lambda b: b.line):
            now |= {b.name: _fill(b.value, now) for b in together}
        return now

    def _given(
        self,
        unit: Node,
        step: Node,
        symbols: _Symbols,
        inside: _Symbols,
        job: Node | None,
    ) -> _Given:
        """What the DD statements of *step* say. *inside* are the symbols of the
        procedure it calls."""
        given: _Given = {}
        name = ""
        current = given.setdefault(name, [])
        for a in self._dds[step.node_id]:
            if a.external is not None:
                name, current = a.external, []
                # Of two with one name, programs only see the first
                given[f"{name} {a.line}" if name in given else name] = current
            now = self._symbols(unit, a.line, symbols)
            # The manual does not say which value counts for a changed statement
            now = {k: v for k, v in {**now, **inside}.items() if now.get(k, v) == v}
            current.append(self._dataset(a, name, now, step, job or unit, job is None))
        return given

    def _dataset(
        self,
        a: DataAccess,
        name: str,
        symbols: _Symbols,
        step: Node,
        owner: Node,
        default: bool,
    ) -> Access | str:
        """The dataset of one DD statement, or what it says instead."""
        written = a.store.name
        if a.store.kind == "none":
            return written
        text = None if written.startswith("*.") else _fill(written, symbols)
        if text is None:
            why = "variable-value-unknown"
            return Access(step.node_id, None, written, a.op, a.line, "unresolved", why)
        if text == "NULLFILE":
            return "DUMMY"
        label: Resolution = "exact"
        why = "named-store"
        if text != written:
            label = "heuristic" if default else "exact"
            why = "symbol-default" if default else "symbol-value"
        store = StoreRef(
            a.store.kind,
            text.partition("(")[0],  # of a library or a group of generations
            owner.node_id if text.startswith("&&") else "",
        )
        return Access(step.node_id, store, name, a.op, a.line, label, why)

    def _by_step(self, given: _Given, procedure: Node) -> dict[str, _Given]:
        """What *given* says about the DD statements of each step of *procedure*."""
        steps = self._steps[procedure.node_id]
        step = steps[0].entity.name if steps else ""
        out: dict[str, _Given] = {}
        for name, dds in given.items():
            of_step, _, short = name.rpartition(".")
            step = of_step or step
            out.setdefault(step, {}).setdefault(short, dds)
        return out

    def _give(self, given: _Given, program: str, sure: Resolution) -> None:
        """Connects the files of *program*, and of those it calls, to *given*."""
        for runs, how in self._reach(program).items():
            for name, a in self._files[runs]:
                for dd in _datasets(given.get(name, ())):
                    if dd.store is not None:
                        label = weakest(sure, how, a.resolution, dd.resolution)
                        self._keep(
                            replace(
                                a,
                                store=dd.store,
                                dst_ref=name,
                                resolution=label,
                                reason=EXTERNAL_NAME,
                            )
                        )

    def _reach(self, program: str) -> Mapping[str, Resolution]:
        """The programs that run when *program* runs, and how sure that is."""
        if program not in self._reached:
            found: dict[str, Resolution] = {program: "exact"}
            labels: tuple[Resolution, ...] = ("exact", "heuristic")
            for label in labels:
                todo = list(found)
                while todo:
                    for called, sure in self._calls[todo.pop()]:
                        if called not in found and weakest(sure, label) == label:
                            found[called] = label
                            todo.append(called)
            self._reached[program] = found
        return self._reached[program]

    def _keep(self, a: Access) -> None:
        """Keeps *a*. When it is found twice, the surer one counts."""
        key = (a.src_id, a.store, a.dst_ref, a.op, a.line)
        old = self._found.get(key)
        if old is None or weakest(old.resolution, a.resolution) != a.resolution:
            self._found[key] = a
