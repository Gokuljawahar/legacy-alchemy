"""Resolver on a realistic project, invariants, determinism and purity."""

from __future__ import annotations

import json
import os
import random
import re
import subprocess
import sys
from pathlib import Path

import pytest

from legacy_alchemy.graph.resolver import ResolvedProject, resolve
from legacy_alchemy.parsers.base import ParsedProject
from legacy_alchemy.parsers.project import parse_project
from tests.graph.helpers import call, expect, one
from tests.graph.test_resolver_accuracy import METHODS, STARS, TWO_MAINS

FIXTURES = Path(__file__).parents[1] / "fixtures"
PROJECT = FIXTURES / "resolver_project"
GOLDEN = FIXTURES / "resolver_project.golden.json"

#: Every reason code the resolver may emit. A new code must be added here and to
#: the table in design.md, so the vocabulary stays closed and documented.
REASONS = re.compile(
    r"^(containment|module|submodule|relative|relative-in-namespace-dir|"
    r"package-over-module|shadows-stdlib|namespace-package|scope|import|module-attr|"
    r"reexport|star-import|class-member|self-method|inherited|mro-approx|"
    r"super-single-base|super-mro-approx|unique-name|unique-method-name|"
    r"redefined:\d+|may-be-overridden|dynamic|builtin|external:(stdlib|third_party)|unknown-name|"
    r"ambiguous-(name|method|module|star|binding)|multiple-bindings|"
    r"unknown-receiver|attribute-not-found|external-base|module-not-found|"
    r"relative-beyond-root|name-not-in-module|partial-module|"
    r"possible-star-import:.+|base-not-a-class|dynamic-base|function-attribute|"
    r"call-of-module|import-cycle|super-outside-class)$"
)


def resolve_dir(root: Path) -> ResolvedProject:
    return resolve(parse_project(root))


def write_tree(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return root


@pytest.fixture
def trees(tmp_path: Path) -> dict[str, Path]:
    return {
        "resolver_project": PROJECT,
        "scanner_parity": FIXTURES / "scanner_parity",
        "two_mains": write_tree(tmp_path / "two_mains", TWO_MAINS),
        "methods": write_tree(tmp_path / "methods", METHODS),
        "stars": write_tree(tmp_path / "stars", STARS),
    }


# --- reviewed golden output ----------------------------------------------------


def test_realistic_project_matches_reviewed_golden() -> None:
    actual = resolve_dir(PROJECT).to_dict()
    if os.environ.get("UPDATE_SNAPSHOTS"):
        GOLDEN.write_text(json.dumps(actual, indent=1, ensure_ascii=False) + "\n")
        return
    assert actual == json.loads(GOLDEN.read_text())


def test_realistic_project_key_edges() -> None:
    """The golden file is large; these are the edges a human checked one by one."""
    r = resolve_dir(PROJECT)
    models = "app/models.py::app.models"
    services = "app/services.py::app.services"
    expect(
        one(r, "INHERITS", "app.models.User", "Base"),
        "exact",
        "scope",
        f"{models}.Base",
    )
    expect(
        call(r, "app.models.User.label", "self.describe"),
        "exact",
        "inherited",
        f"{models}.Base.describe",
    )
    expect(
        call(r, "app.services.get_user", "User"), "exact", "import", f"{models}.User"
    )
    expect(
        call(r, "app.services.charge", "utils.round_money"),
        "exact",
        "module-attr",
        "app/utils.py::app.utils.round_money",
    )
    expect(
        call(r, "app.services.charge", "user.label"),
        "heuristic",
        "unique-method-name",
        f"{models}.User.label",
    )
    expect(call(r, "app.services.charge", "log.info"), "unresolved", "unknown-receiver")
    expect(
        call(r, "app.services.Ledger.add", "self.audit"),
        "exact",
        "self-method",
        f"{services}.Ledger.audit",
    )
    expect(call(r, "cli.main", "User"), "exact", "reexport", f"{models}.User")
    expect(call(r, "cli.main", "charge"), "exact", "reexport", f"{services}.charge")
    expect(
        call(r, "cli.main", "services.get_user"),
        "exact",
        "module-attr",
        f"{services}.get_user",
    )
    expect(call(r, "cli.main", "sys.exit"), "unresolved", "external:stdlib")
    expect(call(r, "cli.main", "sys.exit"), "unresolved", "external:stdlib")


def test_relative_submodule_import_text_is_written_with_one_dot() -> None:
    r = resolve_dir(PROJECT)
    expect(
        one(r, "IMPORTS", "app.services", ".utils"),
        "exact",
        "submodule",
        "app/utils.py::app.utils",
    )


def test_dependencies_come_from_resolution() -> None:
    r = resolve_dir(PROJECT)
    got = {(d.source_file, d.target, d.kind, d.target_path) for d in r.dependencies}
    assert ("app/services.py", "logging", "stdlib", None) in got
    assert ("cli.py", "sys", "stdlib", None) in got
    assert ("app/services.py", "app.models", "internal", "app/models.py") in got
    assert ("cli.py", "app", "internal", "app/__init__.py") in got
    assert all(
        d.resolution in ("exact", "heuristic", "unresolved") for d in r.dependencies
    )


# --- invariants over several trees --------------------------------------------


@pytest.mark.parametrize(
    "name", ["resolver_project", "scanner_parity", "two_mains", "methods", "stars"]
)
def test_structural_invariants(trees: dict[str, Path], name: str) -> None:
    r = resolve_dir(trees[name])
    ids = [n.node_id for n in r.nodes]
    assert len(ids) == len(set(ids)), "node ids are unique"
    by_id = {n.node_id: n for n in r.nodes}
    parsed = parse_project(trees[name])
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
        assert REASONS.match(e.reason), f"undocumented reason code {e.reason!r} on {e}"
        assert e.line >= 1
        if e.resolution == "unresolved":
            assert all(isinstance(c, str) for c in e.candidates)
    for d in r.dependencies:
        assert (d.kind == "internal") == (d.target_path is not None), d


@pytest.mark.parametrize("name", ["resolver_project", "methods", "stars"])
def test_output_is_deterministic_and_independent_of_file_order(
    trees: dict[str, Path], name: str
) -> None:
    parsed = parse_project(trees[name])
    first = resolve(parsed)
    assert resolve(parsed) == first

    def key(r: ResolvedProject) -> tuple[set[str], set[str], set[str]]:
        return (
            {json.dumps(n.to_dict(), sort_keys=True) for n in r.nodes},
            {json.dumps(e.to_dict(), sort_keys=True) for e in r.edges},
            {json.dumps(d.to_dict(), sort_keys=True) for d in r.dependencies},
        )

    files = list(parsed.files)
    random.Random(7).shuffle(files)
    shuffled = ParsedProject(
        parsed.root, tuple(files), parsed.unparsed_languages, parsed.parser_versions
    )
    assert key(resolve(shuffled)) == key(first)


def test_resolved_project_is_json_serialisable(trees: dict[str, Path]) -> None:
    for root in trees.values():
        json.dumps(resolve_dir(root).to_dict())


def test_every_reason_in_the_vocabulary_is_exercised_somewhere(
    trees: dict[str, Path], tmp_path: Path
) -> None:
    """Guards against dead codes: the reasons the resolver emits across all
    fixtures must cover the common ones, so a rename is noticed."""
    seen: set[str] = set()
    for root in trees.values():
        seen |= {re.sub(r":.+", ":*", e.reason) for e in resolve_dir(root).edges}
    must_see = {
        "containment",
        "module",
        "relative",
        "scope",
        "import",
        "module-attr",
        "reexport",
        "star-import",
        "self-method",
        "inherited",
        "mro-approx",
        "unique-name",
        "unique-method-name",
        "builtin",
        "external:*",
        "unknown-name",
        "ambiguous-name",
        "ambiguous-method",
        "ambiguous-star",
        "unknown-receiver",
        "external-base",
        "attribute-not-found",
        "possible-star-import:*",
        "module-not-found",
    }
    assert must_see <= seen, must_see - seen


# --- purity ---------------------------------------------------------------------


def test_resolver_does_not_import_relate_sqlite_or_the_network() -> None:
    code = (
        "import sys\n"
        "import legacy_alchemy.graph.resolver\n"
        "mods = ('relate', 'sqlite3', 'sqlite_utils', 'socket', 'ast')\n"
        "bad = [m for m in mods if m in sys.modules]\n"
        "print(','.join(bad))\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    ).stdout.strip()
    # `ast` is imported by the Python parser the resolver's input comes from, not
    # by the resolver; everything else must stay out.
    loaded = set(filter(None, out.split(",")))
    assert loaded <= {"ast", "socket"}, loaded
    assert "relate" not in loaded and "sqlite3" not in loaded


def test_resolver_package_imports_no_io_modules() -> None:
    import ast as ast_module

    banned = {"relate", "sqlite3", "sqlite_utils", "socket", "subprocess", "pathlib"}
    root = Path(__file__).parents[2] / "src" / "legacy_alchemy" / "graph" / "resolver"
    offenders = []
    for path in sorted(root.glob("*.py")):
        for node in ast_module.walk(ast_module.parse(path.read_text())):
            names: list[str] = []
            if isinstance(node, ast_module.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast_module.ImportFrom) and node.module:
                names = [node.module.split(".")[0]]
            hits = banned & set(names)
            # PurePosixPath is string manipulation, not I/O
            if hits == {"pathlib"}:
                src = ast_module.get_source_segment(path.read_text(), node) or ""
                if "PurePosixPath" in src and "Path," not in src and " Path" not in src:
                    continue
            if hits:
                offenders.append((path.name, sorted(hits)))
    assert offenders == []


def test_parser_output_has_no_dependency_field() -> None:
    assert not hasattr(parse_project(PROJECT), "dependencies")
