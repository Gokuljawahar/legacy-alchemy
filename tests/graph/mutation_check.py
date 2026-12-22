"""Mutation check for the resolver's labels (run by hand, not collected by pytest).

    python tests/graph/mutation_check.py

Each mutation edits one line of the resolver (or of the file and folder it
names, such as a parser) so that it guesses where it should refuse, or labels a
heuristic as exact. The check passes only if its test folder (`tests/graph`
unless it names another) then fails. A mutation whose pattern is not found in
the source is an error, not a skip: if ruff reformats a line, update the
pattern here.

The source file is restored after every mutation, including on failure.
"""

from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RESOLVER = ROOT / "src" / "legacy_alchemy" / "graph" / "resolver"


@dataclass(frozen=True)
class Mutation:
    name: str
    file: str
    old: str
    new: str
    folder: str = "src/legacy_alchemy/graph/resolver"  # where *file* is
    tests: str = "tests/graph"  # the test folder that must fail


MUTATIONS = [
    Mutation(
        "ambiguous bare name: pick the first candidate instead of refusing",
        "calls.py",
        """            if len(defs) > 1:
                return TUnresolved(
                    "ambiguous-name", text, tuple(sorted(n.node_id for n in defs))
                )""",
        """            if len(defs) > 1:
                return TNode(defs[0], "heuristic", "unique-name")""",
    ),
    Mutation(
        "ambiguous method: pick the first instead of refusing",
        "calls.py",
        """            if len(methods) > 1:
                return TUnresolved(
                    "ambiguous-method", text, tuple(sorted(n.node_id for n in methods))
                )""",
        """            if len(methods) > 1:
                return TNode(methods[0], "heuristic", "unique-method-name")""",
    ),
    Mutation(
        "unique method name labelled exact",
        "calls.py",
        'return TNode(methods[0], "heuristic", "unique-method-name")',
        'return TNode(methods[0], "exact", "unique-method-name")',
    ),
    Mutation(
        "class scope visible from methods",
        "index.py",
        '            if cur.kind != "class":\n                scopes.append(cur)',
        "            scopes.append(cur)",
    ),
    Mutation(
        "star-import match labelled exact",
        "calls.py",
        'label, reason = fold(only.label, only.reason, "heuristic", "star-import")',
        'label, reason = fold(only.label, only.reason, "exact", "star-import")',
    ),
    Mutation(
        "local module shadowing the stdlib labelled exact",
        "imports.py",
        'path, found.package_dir, dotted, "heuristic", "shadows-stdlib"',
        'path, found.package_dir, dotted, "exact", "module"',
    ),
    Mutation(
        "name missing from a partial module reported as undefined",
        "imports.py",
        'return TUnresolved("partial-module", ref)',
        'return TUnresolved("name-not-in-module", ref)',
    ),
    Mutation(
        "two bases treated as single inheritance (exact)",
        "calls.py",
        '"heuristic" if multi else "exact",\n                        "mro-approx" if '
        'multi else "inherited",',
        '"exact",\n                        "inherited",',
    ),
    Mutation(
        "self call stays exact although a subclass overrides the method",
        "calls.py",
        "        over = self.overriders(cls, name)\n",
        "        over: list[Node] = []\n",
    ),
    Mutation(
        "overrides only looked for in direct subclasses",
        "calls.py",
        "            queue.extend(index.get(sub.node_id, []))\n",
        "",
    ),
    Mutation(
        "ambiguous module: take the first root instead of refusing",
        "imports.py",
        """    if len(found.paths) > 1:
        return TUnresolved("ambiguous-module", dotted, found.paths)""",
        """    if len(found.paths) > 1:
        found = type(found)(found.paths[:1], found.package_dir)""",
    ),
    # -- COBOL (task 7) ------------------------------------------------------
    Mutation(
        "COBOL: ambiguous paragraph guessed instead of refused",
        "cobol.py",
        "        if len(found) == 1:\n"
        '            return edge("CALLS", src, text, line, '
        'found[0], "exact", "perform")',
        '        if found:\n            return edge("CALLS", src, text, line, '
        'found[0], "exact", "perform")',
    ),
    Mutation(
        "COBOL: same-section rule for repeated paragraph names dropped",
        "cobol.py",
        "if section is not None and len(same) == 1:",
        "if False:",
    ),
    Mutation(
        "COBOL: PERFORM may reach another program in the same file",
        "cobol.py",
        "            and ancestor_of_kind(index, n, _PROGRAM) is program\n",
        "",
    ),
    Mutation(
        "COBOL: paragraph missing from a partial file reported as not found",
        "cobol.py",
        'if index.files[path].status == "partial"',
        "if False",
    ),
    Mutation(
        "COBOL: ambiguous PROGRAM-ID guessed instead of refused",
        "cobol.py",
        "        if len(found) == 1:\n"
        '            return edge("CALLS", src, text, line, '
        "found[0], found_label, found_reason)",
        '        if found:\n            return edge("CALLS", src, text, line, '
        "found[0], found_label, found_reason)",
    ),
    Mutation(
        "variable target: reassigned variable treated as its VALUE",
        "strategy.py",
        "if len(bindings) == 1 and len(initial) == 1",
        "if len(initial) == 1",
    ),
    Mutation(
        "COBOL: CALL through a constant variable labelled exact",
        "cobol.py",
        'found.value, found.reason, "heuristic")',
        'found.value, found.reason, "exact")',
    ),
    Mutation(
        "variable target: assignment from a non-literal ignored",
        "strategy.py",
        "    if None in values:",
        "    if False:",
    ),
    Mutation(
        "data: store through a constant variable labelled exact",
        "data.py",
        '                            "heuristic",\n'
        "                            found.reason,",
        '                            "exact",\n'
        "                            found.reason,",
    ),
    Mutation(
        "COBOL: ambiguous copybook guessed instead of refused",
        "cobol.py",
        "                if len(found) == 1:\n                    edges.append(",
        "                if found:\n                    edges.append(",
    ),
    # -- PowerBuilder (task 7) -----------------------------------------------
    Mutation(
        "PB: ambiguous object name guessed instead of refused",
        "powerbuilder.py",
        "        if len(found) == 1:\n            return edge(k, src, text, line, "
        'found[0], "exact", reason)',
        "        if found:\n            return edge(k, src, text, line, "
        'found[0], "exact", reason)',
    ),
    Mutation(
        "PB: super:: also searches the caller's own object",
        "powerbuilder.py",
        "ancestors = self._chain(owner)[1:]",
        "ancestors = self._chain(owner)",
    ),
    Mutation(
        "PB: event found by name only, labelled exact",
        "powerbuilder.py",
        '"CALLS", src, text, line, found, "heuristic", "event-by-name"',
        '"CALLS", src, text, line, found, "exact", "event-by-name"',
    ),
    Mutation(
        "PB: redefinition in a descendant ignored",
        "powerbuilder.py",
        "            if self._overridden(found, text, kinds):",
        "            if False:",
    ),
    Mutation(
        "PB: `parent` outside a control taken as the object",
        "powerbuilder.py",
        'return obj if owner is not None and owner.kind == "control" else None',
        "return obj",
    ),
    Mutation(
        "PB: receiver of unknown type guessed as the object",
        "powerbuilder.py",
        "            if len(controls) == 1:\n                return controls[0]\n"
        "        return None",
        "            if len(controls) == 1:\n                return controls[0]\n"
        "        return obj",
    ),
    # -- PowerBuilder overloads -------------------------------------------------
    Mutation(
        "PB: first of several fitting overloads taken instead of refusing",
        "powerbuilder.py",
        "            if len(fit) == 1:\n",
        "            if fit:\n",
    ),
    Mutation(
        "PB: parameter count ignored when choosing an overload",
        "powerbuilder.py",
        "                or len(n.entity.parameters) == arg_count\n",
        "                or True\n",
    ),
    Mutation(
        "PB: an overload in a descendant treated as an override",
        "powerbuilder.py",
        "if params is None or theirs is None or theirs == params:",
        "if True:",
    ),
    Mutation(
        "PB: a call without the Event keyword allowed to reach an event",
        "powerbuilder.py",
        "            kinds = _FUNCTIONS\n",
        "            kinds = _MEMBERS\n",
    ),
    Mutation(
        "PB: an event call chooses among events like an overload",
        "powerbuilder.py",
        "        if kinds == _EVENTS:\n",
        "        if False:\n",
    ),
    Mutation(
        "PB parser: an on X.create block left in the unit around it, not in X",
        "query_driven.py",
        "        if d.owner:\n            owned.append(d)\n",
        "        if False:\n            owned.append(d)\n",
        folder="src/legacy_alchemy/parsers",
        tests="tests/parsers",
    ),
]


def run_tests(tests: str = "tests/graph") -> tuple[bool, list[str]]:
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            tests,
            "-q",
            "--no-cov",
            "-p",
            "no:cacheprovider",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    failed = [
        line.split("::")[1].split(" ")[0]
        for line in proc.stdout.splitlines()
        if line.startswith("FAILED")
    ]
    return proc.returncode != 0, failed


def main() -> int:
    baseline_failed, _ = run_tests()
    if baseline_failed:
        print("The unmutated resolver already fails tests/graph. Fix that first.")
        return 2
    problems = 0
    for number, m in enumerate(MUTATIONS, 1):
        path = ROOT / m.folder / m.file
        source = path.read_text(encoding="utf-8")
        if source.count(m.old) != 1:
            print(
                f"{number}. ERROR  pattern not found exactly once in {m.file}: {m.name}"
            )
            problems += 1
            continue
        path.write_text(source.replace(m.old, m.new, 1), encoding="utf-8", newline="\n")
        try:
            caught, failed = run_tests(m.tests)
        finally:
            path.write_text(source, encoding="utf-8", newline="\n")
        status = "CAUGHT" if caught else "MISSED"
        by = f" by {failed[0]}" if failed else ""
        print(f"{number}. {status}  {m.name}{by}")
        problems += 0 if caught else 1
    after_failed, _ = run_tests()
    if after_failed:
        print("Resolver is not back to green after the run. Check git diff.")
        return 2
    print(f"\n{len(MUTATIONS) - problems} of {len(MUTATIONS)} mutations caught")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
