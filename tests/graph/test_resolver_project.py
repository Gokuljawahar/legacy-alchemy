"""Resolver on a realistic project, invariants, determinism and purity.

The project in `tests/fixtures/resolver_project/` has two COBOL programs, a
copybook, two PowerBuilder windows, a JCL job and a cataloged procedure.
Parsing it needs the COBOL, PowerBuilder and JCL grammars; CI builds them and
fails when they cannot run.
"""

from __future__ import annotations

import json
import os
import random
import re
import subprocess
import sys
from pathlib import Path

import pytest

from legacy_alchemy.core.model import ParsedFile
from legacy_alchemy.graph.resolver import ResolvedProject, resolve
from legacy_alchemy.parsers.base import ParsedProject
from legacy_alchemy.parsers.project import parse_project
from legacy_alchemy.parsers.registry import get_parser
from tests.graph.helpers import call, expect, one
from tests.graph.test_resolver_cobol import MAIN, perform, program
from tests.graph.test_resolver_cobol import call as cobol_call

FIXTURES = Path(__file__).parents[1] / "fixtures"
PROJECT = FIXTURES / "resolver_project"
GOLDEN = FIXTURES / "resolver_project.golden.json"

#: Every reason code the resolver may emit. A new code must be added here, so
#: the vocabulary stays closed and a rename is noticed.
REASONS = re.compile(
    r"^(containment|perform|perform-same-section|ambiguous-paragraph|"
    r"paragraph-not-found|partial-module|program-call|ambiguous-program|"
    r"program-not-in-project|constant-variable|variable-not-constant|"
    r"variable-several-values|variable-value-unknown|copybook|ambiguous-copybook|"
    r"copybook-not-in-project|ancestor|ancestor-not-in-project|super-call|"
    r"not-in-ancestor|own-member|inherited-member|overridden-in-descendant|"
    r"receiver-type-unknown|not-in-project|open-object|open-object-not-in-project|"
    r"create-object|ambiguous-create-object|global-function|event-by-name|"
    r"ambiguous-event|"
    r"ambiguous-overload|no-matching-overload|owner-not-declared|named-store|"
    r"dynamic-store|procedure|ambiguous-procedure|procedure-not-in-project|"
    r"test-language|no-target|ambiguous)$"
)


def _grammars_built() -> bool:
    return all(
        getattr(get_parser(lang), "available", False)
        for lang in ("cobol", "powerbuilder", "jcl")
    )


needs_grammars = pytest.mark.skipif(
    not _grammars_built(),
    reason="run `legacy-alchemy grammars build cobol powerbuilder jcl`",
)


def resolve_dir(root: Path) -> ResolvedProject:
    return resolve(parse_project(root))


def facts_project() -> ParsedProject:
    """COBOL facts written by hand: exact, ambiguous, missing and partial cases."""
    a = program(
        "a.cbl",
        "A",
        MAIN,
        calls=(
            perform("A.S1.START", "READ", 12),
            perform("A.S3.GO", "EXIT", 73),
            perform("A.S1.START", "NOPE", 13),
            cobol_call("A.S1.START", "B", 14),
            cobol_call("A.S1.START", "ZZZ", 15),
        ),
    )
    b = program("sub/b.cbl", "B", [("paragraph", "B.MAIN", 5, 9)], partial=True)
    z = program("sub/zzz.cbl", "OTHER", partial=True)
    jcl = ParsedFile(path="jobs/run.jcl", language="jcl", lines=4)
    return ParsedProject(root=".", files=(a, b, z, jcl))


@pytest.fixture
def projects() -> dict[str, ParsedProject]:
    found = {"facts": facts_project()}
    if _grammars_built():
        found["resolver_project"] = parse_project(PROJECT)
    return found


# --- reviewed golden output ----------------------------------------------------


@needs_grammars
def test_realistic_project_matches_reviewed_golden() -> None:
    actual = resolve_dir(PROJECT).to_dict()
    if os.environ.get("UPDATE_SNAPSHOTS"):
        GOLDEN.write_text(
            json.dumps(actual, indent=1, ensure_ascii=False) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        return
    assert actual == json.loads(GOLDEN.read_text(encoding="utf-8"))


@needs_grammars
def test_realistic_project_key_edges() -> None:
    """The golden file is large; these are the edges a human checked one by one."""
    r = resolve_dir(PROJECT)
    one_c = "cobol/CBACT01C.cbl::CBACT01C"
    start = "CBACT01C.0000-MAIN.0000-START"
    expect(
        call(r, start, "1000-OPEN-FILES"),
        "exact",
        "perform",
        f"{one_c}.0000-MAIN.1000-OPEN-FILES",
    )
    # WS-PGM has one VALUE, 'CBACT02C', and is never written
    expect(
        call(r, start, "WS-PGM"),
        "heuristic",
        "constant-variable",
        "cobol/CBACT02C.cbl::CBACT02C",
    )
    expect(call(r, start, "CBACT03C"), "unresolved", "program-not-in-project")
    expect(
        call(r, "CBACT01C.0000-MAIN.1000-OPEN-FILES", "WS-NEXT"),
        "unresolved",
        "variable-several-values",
    )
    expect(
        one(r, "INCLUDES", "CBACT01C", "CVACT01Y"),
        "exact",
        "copybook",
        "copy/CVACT01Y.cpy::copy.CVACT01Y",
    )
    expect(
        one(r, "INHERITS", "W_ORDERS", "W_SHEET"),
        "exact",
        "ancestor",
        "pb/w_sheet.srw::W_SHEET",
    )
    open_calls = [e for e in r.edges if e.src_id.endswith("::W_ORDERS.OPEN")]
    super_open = [e for e in open_calls if e.reason == "super-call"]
    assert [e.dst_id for e in super_open] == ["pb/w_sheet.srw::W_SHEET.OPEN"]
    expect(
        call(r, "W_ORDERS.OPEN", "W_ORDER_DETAIL"),
        "unresolved",
        "open-object-not-in-project",
    )
    expect(
        call(r, "W_ORDERS.CB_SAVE.CLICKED", "OF_RESET"),
        "exact",
        "own-member",
        "pb/w_orders.srw::W_ORDERS.OF_RESET",
    )


# --- invariants over several projects ------------------------------------------


def test_structural_invariants(projects: dict[str, ParsedProject]) -> None:
    for name, parsed in projects.items():
        r = resolve(parsed)
        ids = [n.node_id for n in r.nodes]
        assert len(ids) == len(set(ids)), f"{name}: node ids are unique"
        by_id = {n.node_id: n for n in r.nodes}
        assert {n.path for n in r.nodes if n.kind == "module"} == {
            f.path for f in parsed.files
        }
        for n in r.nodes:
            if n.kind != "module":
                assert n.parent_id in by_id, n.node_id
                assert any(
                    e.kind == "DEFINES"
                    and e.src_id == n.parent_id
                    and e.dst_id == n.node_id
                    for e in r.edges
                ), f"no DEFINES edge for {n.node_id}"
        for e in r.edges:
            assert e.src_id in by_id, e
            assert e.dst_id is None or e.dst_id in by_id, e
            assert (e.resolution == "unresolved") == (e.dst_id is None), e
            assert REASONS.match(e.reason), f"undocumented reason {e.reason!r} on {e}"
            assert e.line >= 1
            if e.resolution == "unresolved":
                assert all(isinstance(c, str) for c in e.candidates)


def test_output_is_deterministic_and_independent_of_file_order(
    projects: dict[str, ParsedProject],
) -> None:
    def key(r: ResolvedProject) -> tuple[set[str], set[str]]:
        return (
            {json.dumps(n.to_dict(), sort_keys=True) for n in r.nodes},
            {json.dumps(e.to_dict(), sort_keys=True) for e in r.edges},
        )

    for parsed in projects.values():
        first = resolve(parsed)
        assert resolve(parsed) == first
        files = list(parsed.files)
        random.Random(7).shuffle(files)
        shuffled = ParsedProject(
            parsed.root, tuple(files), parsed.unparsed_languages, parsed.parser_versions
        )
        assert key(resolve(shuffled)) == key(first)


def test_resolved_project_is_json_serialisable(
    projects: dict[str, ParsedProject],
) -> None:
    for parsed in projects.values():
        json.dumps(resolve(parsed).to_dict())


def test_the_refusals_are_exercised() -> None:
    """Guards against dead codes: the facts project must produce the refusals,
    so a rename or a resolver that starts guessing is noticed."""
    seen = {e.reason for e in resolve(facts_project()).edges}
    must_see = {
        "containment",
        "perform",
        "ambiguous-paragraph",
        "paragraph-not-found",
        "program-call",
        # sub/zzz.cbl did not parse fully and is named after ZZZ: not "not found"
        "partial-module",
    }
    assert must_see <= seen, must_see - seen


# --- purity ---------------------------------------------------------------------


def test_resolver_does_not_import_relate_sqlite_or_the_network() -> None:
    code = (
        "import sys\n"
        "import legacy_alchemy.graph.resolver\n"
        "mods = ('relate', 'sqlite3', 'sqlite_utils', 'socket')\n"
        "bad = [m for m in mods if m in sys.modules]\n"
        "print(','.join(bad))\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    ).stdout.strip()
    loaded = set(filter(None, out.split(",")))
    assert loaded <= {"socket"}, loaded


def test_resolver_package_imports_no_io_modules() -> None:
    import ast as ast_module

    banned = {"relate", "sqlite3", "sqlite_utils", "socket", "subprocess", "pathlib"}
    root = Path(__file__).parents[2] / "src" / "legacy_alchemy" / "graph" / "resolver"
    offenders = []
    for path in sorted(root.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        for node in ast_module.walk(ast_module.parse(text)):
            names: list[str] = []
            if isinstance(node, ast_module.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast_module.ImportFrom) and node.module:
                names = [node.module.split(".")[0]]
            hits = banned & set(names)
            # PurePosixPath is string manipulation, not I/O
            if hits == {"pathlib"}:
                src = ast_module.get_source_segment(text, node) or ""
                if "PurePosixPath" in src and "Path," not in src and " Path" not in src:
                    continue
            if hits:
                offenders.append((path.name, sorted(hits)))
    assert offenders == []


def test_parser_output_has_no_dependency_field(tmp_path: Path) -> None:
    (tmp_path / "a.tl").write_text("def a\n", encoding="utf-8")
    assert not hasattr(parse_project(tmp_path), "dependencies")
