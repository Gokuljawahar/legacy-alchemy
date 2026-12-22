"""Compare the old engine (`parsing.py`) with `QueryDrivenParser` (task 6).

    python scripts/compare_parsers.py [FILE_OR_DIR ...]

Default inputs: the COBOL and PowerBuilder conformance fixtures. For every file
both engines can parse, the new facts are mapped back into the old shape using
the changes made on purpose (DESIGN_CHANGES, each with its reason). Whatever
still differs is printed as UNEXPLAINED and makes the exit code 1.
"""

from __future__ import annotations

import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from legacy_alchemy import parsing
from legacy_alchemy.core.model import ParsedFile
from legacy_alchemy.parsers.registry import get_parser_for

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUTS = [
    ROOT / "tests" / "parsers" / "fixtures" / "cobol",
    ROOT / "tests" / "parsers" / "fixtures" / "powerbuilder",
]

#: Differences made on purpose. The comparison undoes each one before diffing.
DESIGN_CHANGES = {
    "module-unit": "The new engine adds one `module` unit per file (qualified "
    "name = path). References outside any unit belong to it; the old engine "
    "used caller None.",
    "module-names": "Old `module_names` (PROGRAM-ID, PB export name) is dropped: "
    "the program or object unit carries the name.",
    "qualifier-split": "Old call/data targets were 'QUALIFIER.NAME'; the new "
    "model keeps the name and puts the qualifier (super, object, SQL schema) "
    "in its own field.",
    "inherit-as-bases": "Old `inherit` references become `Unit.bases` of the "
    "enclosing unit, as Python classes already do.",
    "variable-kept": "The old engine replaced CALL WS-PGM / DATASET(WS-FILE) "
    "with the variable's VALUE inside the parser. The new engine reports the "
    "variable (form 'variable') plus a ValueBinding, and leaves the choice to "
    "the resolver (task 7), which must also check the variable is never "
    "reassigned.",
    "bindings-new": "ValueBinding facts are new; the old engine used constants "
    "internally and did not output them.",
    "redefinition-suffix": "A name defined twice in one parent gets '#2' "
    "(ARCHITECTURE.md section 4); the old engine emitted the same qualname "
    "twice.",
    "errors-as-diagnostics": "Old error_nodes/error_lines counts become one "
    "error Diagnostic per outermost ERROR or MISSING node; any error marks the "
    "file partial (R2.3).",
}


@dataclass
class Report:
    path: str
    applied: Counter[str] = field(default_factory=Counter)
    old_only: list[str] = field(default_factory=list)
    new_only: list[str] = field(default_factory=list)


def _old_facts(old: parsing.ParsedFile) -> set[tuple[Any, ...]]:
    facts: set[tuple[Any, ...]] = set()
    for s in old.symbols:
        facts.add(("unit", s.kind, s.qualname, s.start_line, s.end_line, s.parent))
    for r in old.references:
        if r.kind == "call":
            facts.add(("call", r.caller, r.target, r.line, r.scope))
        elif r.kind == "include":
            facts.add(("include", r.caller, r.target, r.line))
        elif r.kind == "inherit":
            facts.add(("inherit", r.caller, r.target))
        elif r.kind == "data":
            facts.add(("data", r.caller, r.data_kind, r.target, r.op, r.line))
    return facts


def _new_as_old(new: ParsedFile, report: Report) -> set[tuple[Any, ...]]:
    module = new.entities[0].qualified_name
    report.applied["module-unit"] += 1

    def caller(q: str) -> str | None:
        return None if q == module else _plain(q)

    def _plain(q: str) -> str:
        if "#" in q:
            report.applied["redefinition-suffix"] += 1
            return ".".join(p.split("#")[0] for p in q.split("."))
        return q

    constants: dict[str, set[str | None]] = {}
    for b in new.bindings:
        report.applied["bindings-new"] += 1
        if b.initial:  # the old engine only knew VALUE clauses
            constants.setdefault(b.name, set()).add(b.value)
    single = {k: next(iter(v)) for k, v in constants.items() if len(v) == 1}

    def via(target: str, applies: bool) -> str:
        value = single.get(target)
        if applies and value is not None:
            report.applied["variable-kept"] += 1
            return value
        return target

    def qualified(name: str, qualifier: str | None) -> str:
        if qualifier:
            report.applied["qualifier-split"] += 1
            return f"{qualifier}.{name}"
        return name

    facts: set[tuple[Any, ...]] = set()
    for u in new.entities[1:]:
        parent = None if u.parent == module else _plain(u.parent or "")
        facts.add(
            (
                "unit",
                u.kind,
                _plain(u.qualified_name),
                u.span.start_line,
                u.span.end_line,
                parent,
            )
        )
        for b in u.bases:
            report.applied["inherit-as-bases"] += 1
            facts.add(("inherit", _plain(u.qualified_name), b))
    for c in new.calls:
        target = via(qualified(c.callee_text, c.qualifier), c.scope == "program")
        facts.add(("call", caller(c.caller), target, c.line, c.scope))
    for i in new.includes:
        facts.add(("include", caller(i.scope), i.target, i.line))
    for a in new.data_accesses:
        target = via(qualified(a.store.name, a.store.qualifier), True)
        facts.add(("data", caller(a.scope), a.store.kind, target, a.op, a.line))
    return facts


def compare(path: Path) -> Report | None:
    rel = path.name
    parser = get_parser_for(rel)
    if parser is None:
        return None
    raw = path.read_bytes()
    old = parsing.parse(parser.language, raw)
    new = parser.parse_file(rel, raw.decode("utf-8", errors="replace"))
    report = Report(rel)
    if old.module_names:
        report.applied["module-names"] += 1
    if old.error_nodes or new.diagnostics:
        report.applied["errors-as-diagnostics"] += 1
    old_facts = _old_facts(old)
    new_facts = _new_as_old(new, report)
    report.old_only = sorted(map(repr, old_facts - new_facts))
    report.new_only = sorted(map(repr, new_facts - old_facts))
    # Inherit references the old engine attached to no unit (caller None) have
    # no Unit to become a base of; report them, they are real differences.
    return report


def _files(inputs: list[Path]) -> list[Path]:
    out: list[Path] = []
    for p in inputs:
        out.extend(
            sorted(x for x in p.rglob("*") if x.is_file()) if p.is_dir() else [p]
        )
    return [p for p in out if get_parser_for(p.name) is not None]


def main(argv: list[str]) -> int:
    inputs = [Path(a) for a in argv] or DEFAULT_INPUTS
    files = _files(inputs)
    unexplained = 0
    totals: Counter[str] = Counter()
    for path in files:
        report = compare(path)
        if report is None:
            continue
        totals.update(report.applied)
        status = "same" if not (report.old_only or report.new_only) else "DIFFERS"
        print(f"{report.path}: {status}")
        for line in report.old_only:
            print(f"  UNEXPLAINED old only: {line}")
        for line in report.new_only:
            print(f"  UNEXPLAINED new only: {line}")
        unexplained += len(report.old_only) + len(report.new_only)
    print()
    print(f"{len(files)} files. Design changes applied:")
    for key, reason in DESIGN_CHANGES.items():
        print(f"- {key} ({totals[key]}x): {reason}")
    print(f"\nUnexplained differences: {unexplained}")
    return 1 if unexplained else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
