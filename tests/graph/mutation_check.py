"""Mutation check for the resolver's labels (run by hand, not collected by pytest).

    python tests/graph/mutation_check.py

Each mutation edits one line of the resolver so that it guesses where it should
refuse, or labels a heuristic as exact. The check passes only if `tests/graph`
then fails. A mutation whose pattern is not found in the source is an error, not
a skip: if ruff reformats a line, update the pattern here.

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
]


def run_tests() -> tuple[bool, list[str]]:
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "tests/graph",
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
        path = RESOLVER / m.file
        source = path.read_text()
        if source.count(m.old) != 1:
            print(
                f"{number}. ERROR  pattern not found exactly once in {m.file}: {m.name}"
            )
            problems += 1
            continue
        path.write_text(source.replace(m.old, m.new, 1))
        try:
            caught, failed = run_tests()
        finally:
            path.write_text(source)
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
