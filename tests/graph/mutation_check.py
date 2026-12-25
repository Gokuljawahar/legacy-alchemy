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


@dataclass(frozen=True)
class Mutation:
    name: str
    file: str
    old: str
    new: str
    folder: str = "src/legacy_alchemy/graph/resolver"  # where *file* is
    tests: str = "tests/graph"  # the test folder that must fail


MUTATIONS = [
    # -- every language ----------------------------------------------------
    Mutation(
        "a name defined twice in one file: both get the same node id",
        "index.py",
        "            count = seen.get(entity.qualified_name, 0) + 1\n",
        "            count = 1\n",
    ),
    Mutation(
        "a call attributed to the first definition, not the one containing it",
        "index.py",
        "        pool = containing or candidates\n",
        "        pool = candidates\n",
    ),
    Mutation(
        "a partial file's nodes marked parsed",
        "index.py",
        '            if f.status == "partial"\n',
        "            if False\n",
    ),
    # -- COBOL (task 7) ------------------------------------------------------
    Mutation(
        "COBOL: ambiguous paragraph guessed instead of refused",
        "resolver.py",
        "        if len(found) == 1:\n"
        '            return edge("CALLS", src, text, line, '
        'found[0], "exact", "perform")',
        '        if found:\n            return edge("CALLS", src, text, line, '
        'found[0], "exact", "perform")',
        folder="src/legacy_alchemy/languages/cobol",
    ),
    Mutation(
        "COBOL: same-section rule for repeated paragraph names dropped",
        "resolver.py",
        "if section is not None and len(same) == 1:",
        "if False:",
        folder="src/legacy_alchemy/languages/cobol",
    ),
    Mutation(
        "COBOL: PERFORM may reach another program in the same file",
        "resolver.py",
        "            and ancestor_of_kind(index, n, _PROGRAM) is program\n",
        "",
        folder="src/legacy_alchemy/languages/cobol",
    ),
    Mutation(
        "COBOL: paragraph missing from a partial file reported as not found",
        "resolver.py",
        'if index.files[path].status == "partial"',
        "if False",
        folder="src/legacy_alchemy/languages/cobol",
    ),
    Mutation(
        "COBOL: ambiguous PROGRAM-ID guessed instead of refused",
        "resolver.py",
        "        if len(found) == 1:\n"
        '            return edge("CALLS", src, text, line, '
        "found[0], found_label, found_reason)",
        '        if found:\n            return edge("CALLS", src, text, line, '
        "found[0], found_label, found_reason)",
        folder="src/legacy_alchemy/languages/cobol",
    ),
    Mutation(
        "variable target: reassigned variable treated as its VALUE",
        "strategy.py",
        "if len(bindings) == 1 and len(initial) == 1",
        "if len(initial) == 1",
    ),
    Mutation(
        "COBOL: CALL through a constant variable labelled exact",
        "resolver.py",
        'found.value, found.reason, "heuristic")',
        'found.value, found.reason, "exact")',
        folder="src/legacy_alchemy/languages/cobol",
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
        "resolver.py",
        "                if len(found) == 1:\n                    edges.append(",
        "                if found:\n                    edges.append(",
        folder="src/legacy_alchemy/languages/cobol",
    ),
    # -- JCL ------------------------------------------------------------------
    Mutation(
        "JCL: first of several programs taken instead of refusing",
        "resolver.py",
        "                    if len(found) == 1:\n",
        "                    if found:\n",
        folder="src/legacy_alchemy/languages/jcl",
    ),
    Mutation(
        "JCL: program missing while COBOL is partial reported as not found",
        "resolver.py",
        '"partial-module" if partial else "program-not-in-project"',
        '"program-not-in-project"',
        folder="src/legacy_alchemy/languages/jcl",
    ),
    Mutation(
        "JCL: in-stream procedure not preferred over a cataloged one",
        "resolver.py",
        "                    pick = here if here else found\n",
        "                    pick = found\n",
        folder="src/legacy_alchemy/languages/jcl",
    ),
    Mutation(
        "JCL: first of several procedures taken instead of refusing",
        "resolver.py",
        "                    if len(pick) == 1:\n",
        "                    if pick:\n",
        folder="src/legacy_alchemy/languages/jcl",
    ),
    Mutation(
        "JCL: EXEC PGM may reach a procedure",
        "resolver.py",
        '            elif language in self.languages and node.kind == "procedure":\n'
        "                procedures.setdefault(node.entity.name, []).append(node)\n",
        '            elif language in self.languages and node.kind == "procedure":\n'
        "                procedures.setdefault(node.entity.name, []).append(node)\n"
        "                programs.setdefault(node.entity.name, []).append(node)\n",
        folder="src/legacy_alchemy/languages/jcl",
    ),
    Mutation(
        "parser: an end statement (JCL PEND) does not close its unit",
        "query_driven.py",
        "                last = end if ekind == kind else siblings[index[end.id] - 1]\n"
        "                break\n",
        "                break\n",
        folder="src/legacy_alchemy/parsers",
        tests="tests/parsers",
    ),
    # -- PowerBuilder (task 7) -----------------------------------------------
    Mutation(
        "PB: ambiguous object name guessed instead of refused",
        "resolver.py",
        "        if len(found) == 1:\n            return edge(k, src, text, line, "
        'found[0], "exact", reason)',
        "        if found:\n            return edge(k, src, text, line, "
        'found[0], "exact", reason)',
        folder="src/legacy_alchemy/languages/powerbuilder",
    ),
    Mutation(
        "PB: super:: also searches the caller's own object",
        "resolver.py",
        "ancestors = self._chain(owner)[1:]",
        "ancestors = self._chain(owner)",
        folder="src/legacy_alchemy/languages/powerbuilder",
    ),
    Mutation(
        "PB: event found by name only, labelled exact",
        "resolver.py",
        '"CALLS", src, text, line, found, "heuristic", "event-by-name"',
        '"CALLS", src, text, line, found, "exact", "event-by-name"',
        folder="src/legacy_alchemy/languages/powerbuilder",
    ),
    Mutation(
        "PB: redefinition in a descendant ignored",
        "resolver.py",
        "            if self._overridden(found, text, kinds):",
        "            if False:",
        folder="src/legacy_alchemy/languages/powerbuilder",
    ),
    Mutation(
        "PB: `parent` outside a control taken as the object",
        "resolver.py",
        'return obj if owner is not None and owner.kind == "control" else None',
        "return obj",
        folder="src/legacy_alchemy/languages/powerbuilder",
    ),
    Mutation(
        "PB: receiver of unknown type guessed as the object",
        "resolver.py",
        "            if len(controls) == 1:\n                return controls[0]\n"
        "        return None",
        "            if len(controls) == 1:\n                return controls[0]\n"
        "        return obj",
        folder="src/legacy_alchemy/languages/powerbuilder",
    ),
    # -- PowerBuilder overloads -------------------------------------------------
    Mutation(
        "PB: first of several fitting overloads taken instead of refusing",
        "resolver.py",
        "            if len(fit) == 1:\n",
        "            if fit:\n",
        folder="src/legacy_alchemy/languages/powerbuilder",
    ),
    Mutation(
        "PB: parameter count ignored when choosing an overload",
        "resolver.py",
        "                or len(n.entity.parameters) == arg_count\n",
        "                or True\n",
        folder="src/legacy_alchemy/languages/powerbuilder",
    ),
    Mutation(
        "PB: an overload in a descendant treated as an override",
        "resolver.py",
        "if params is None or theirs is None or theirs == params:",
        "if True:",
        folder="src/legacy_alchemy/languages/powerbuilder",
    ),
    Mutation(
        "PB: a call without the Event keyword allowed to reach an event",
        "resolver.py",
        "            kinds = _FUNCTIONS\n",
        "            kinds = _MEMBERS\n",
        folder="src/legacy_alchemy/languages/powerbuilder",
    ),
    Mutation(
        "PB: an event call chooses among events like an overload",
        "resolver.py",
        "        if kinds == _EVENTS:\n",
        "        if False:\n",
        folder="src/legacy_alchemy/languages/powerbuilder",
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
