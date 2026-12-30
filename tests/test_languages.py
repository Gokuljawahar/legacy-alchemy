"""Languages are plug-ins (ARCHITECTURE.md section 3).

A language is one folder: `language.toml`, an optional `query.scm` and an
optional `resolver.py`. The kernel names no language, and a broken language is
skipped with a clear message while the others still work.
"""

from __future__ import annotations

import ast
import sys
from importlib import metadata
from pathlib import Path
from typing import Any

import pytest

from legacy_alchemy import languages
from legacy_alchemy.languages import find_languages, load
from legacy_alchemy.parsers.query_driven import QueryDrivenParser

SRC = Path(__file__).parents[1] / "src" / "legacy_alchemy"
OURS = [
    "clle",
    "cobol",
    "copybook",
    "datawindow",
    "dds_dspf",
    "dds_lf",
    "dds_pf",
    "jcl",
    "pli",
    "plsql",
    "powerbuilder",
    "rpgle",
    "vb6",
]

TOML = """
label = "Demo"
family = "demo"
extensions = [".DMO"]

[grammar]
id = "demo"
repo = "https://example.invalid/demo.git"
commit = "{commit}"
license = "MIT"
"""

RESOLVER = """
class Resolver:
    languages = ("demo",)

    def resolve(self, index):
        from legacy_alchemy.graph.resolver.strategy import StrategyResult

        return StrategyResult()
"""


def make_language(
    root: Path,
    package: str,
    toml: str = TOML.format(commit="a" * 40),
    query: str | None = "(x) @definition.thing",
    resolver: str | None = RESOLVER,
) -> Path:
    folder = root / package
    folder.mkdir(parents=True)
    (folder / "__init__.py").write_text("", encoding="utf-8")
    (folder / "language.toml").write_text(toml, encoding="utf-8")
    if query is not None:
        (folder / "query.scm").write_text(query, encoding="utf-8")
    if resolver is not None:
        (folder / "resolver.py").write_text(resolver, encoding="utf-8")
    return folder


@pytest.fixture
def on_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.syspath_prepend(str(tmp_path))
    yield tmp_path
    for name in [m for m in sys.modules if m.startswith("demo_")]:
        del sys.modules[name]


@pytest.fixture
def fresh() -> Any:
    """`find_languages` is cached; tests that change what it finds clear it."""
    find_languages.cache_clear()
    yield
    find_languages.cache_clear()


# --- our languages ---------------------------------------------------------------


def test_every_folder_in_the_package_is_a_language() -> None:
    found = find_languages()
    assert found.errors == {}
    assert sorted(found.languages) == OURS
    for lang in found.languages.values():
        assert lang.folder == SRC / "languages" / lang.id
        assert lang.extensions and all(e == e.lower() for e in lang.extensions)


def test_the_parsed_languages_have_a_query_and_some_have_a_resolver() -> None:
    langs = find_languages().languages
    parsed = ["cobol", "jcl", "plsql", "powerbuilder", "vb6"]
    assert [i for i in OURS if langs[i].query] == parsed
    assert [i for i in OURS if langs[i].resolver] == ["cobol", "jcl", "powerbuilder"]
    assert langs["copybook"].grammar is None


# --- one folder --------------------------------------------------------------------


def test_a_folder_gives_settings_grammar_query_and_resolver(on_path: Path) -> None:
    lang = load(make_language(on_path, "demo_ok"), "demo_ok")
    assert (lang.id, lang.label, lang.extensions) == ("demo_ok", "Demo", (".dmo",))
    assert lang.grammar is not None and lang.grammar.id == "demo"
    assert lang.query == "(x) @definition.thing"
    assert type(lang.resolver).__module__ == "demo_ok.resolver"


def test_the_version_changes_with_the_query_or_the_settings(on_path: Path) -> None:
    """A changed query must parse files again: the parser version follows it."""
    a = load(make_language(on_path, "demo_a"), "demo_a")
    b = load(make_language(on_path, "demo_b", query="(y) @name"), "demo_b")
    c = load(
        make_language(on_path, "demo_c", toml=TOML.format(commit="b" * 40)), "demo_c"
    )
    same = load(make_language(on_path / "again", "demo_a"), "demo_a")
    assert len({a.version, b.version, c.version}) == 3
    assert same.version == a.version
    assert QueryDrivenParser(a).version == f"8-{a.version}"


def test_query_and_resolver_are_optional(on_path: Path) -> None:
    lang = load(make_language(on_path, "demo_bare", query=None, resolver=None), "x")
    assert lang.query == "" and lang.resolver is None


# --- broken languages are skipped, the others still work -------------------------


def _with_extra(monkeypatch: pytest.MonkeyPatch, *extra: tuple[str, Path, str]) -> None:
    real = languages._candidates

    def candidates() -> list[tuple[str, Path, str]]:
        return [*real(), *extra]

    monkeypatch.setattr(languages, "_candidates", candidates)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"toml": "label = \n"}, "TOMLDecodeError"),
        (
            {"toml": 'label = "x"\nfamily = "x"\nextensions = []\ncolour = 1\n'},
            "colour",
        ),
        ({"resolver": "import no_such_module_anywhere\n"}, "ModuleNotFoundError"),
        ({"resolver": "x = 1\n"}, "Resolver"),
    ],
)
def test_a_broken_language_is_skipped_with_a_message(
    on_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fresh: Any,
    change: dict[str, str],
    message: str,
) -> None:
    folder = make_language(on_path, "demo_broken", **change)
    _with_extra(monkeypatch, ("demo_broken", folder, "demo_broken"))
    found = find_languages()
    assert "demo_broken" not in found.languages
    assert message in found.errors["demo_broken"]
    assert sorted(found.languages) == OURS


def test_a_language_defined_twice_keeps_the_first(
    on_path: Path, monkeypatch: pytest.MonkeyPatch, fresh: Any
) -> None:
    folder = make_language(
        on_path, "demo_dup", toml='id = "cobol"\n' + TOML.format(commit="a" * 40)
    )
    _with_extra(monkeypatch, ("demo_dup", folder, "demo_dup"))
    found = find_languages()
    assert found.languages["cobol"].folder == SRC / "languages" / "cobol"
    assert "already defined" in found.errors["demo_dup"]


def test_a_broken_query_is_reported_by_its_parser_and_others_parse() -> None:
    """A query is checked against the grammar when the parser loads it."""
    jcl = find_languages().languages["jcl"]
    from legacy_alchemy import grammars

    if jcl.grammar is None or not grammars.is_built(jcl.grammar):
        pytest.skip("run `legacy-alchemy grammars build jcl`")
    from dataclasses import replace

    broken = QueryDrivenParser(replace(jcl, query="(no_such_node) @name"))
    assert not broken.available
    assert "no_such_node" in broken.load_error
    out = broken.parse_file("a.jcl", "//A JOB\n")
    assert out.diagnostics and out.diagnostics[0].line is None
    assert QueryDrivenParser(jcl).available


# --- languages from other packages ------------------------------------------------


class _EntryPoint:
    def __init__(self, name: str, module: str) -> None:
        self.name = name
        self._module = module

    def load(self) -> Any:
        import importlib

        return importlib.import_module(self._module)


def test_the_entry_point_group_adds_languages(
    on_path: Path, monkeypatch: pytest.MonkeyPatch, fresh: Any
) -> None:
    make_language(on_path, "demo_ext")
    eps = [_EntryPoint("demo", "demo_ext"), _EntryPoint("gone", "demo_missing")]

    def entry_points(group: str) -> list[_EntryPoint]:
        return eps if group == languages.ENTRY_POINT_GROUP else []

    monkeypatch.setattr(metadata, "entry_points", entry_points)
    found = find_languages()
    assert found.languages["demo_ext"].folder == on_path / "demo_ext"
    assert "ModuleNotFoundError" in found.errors["entry point gone"]
    assert set(OURS) <= set(found.languages)


# --- the kernel names no language -------------------------------------------------


def test_the_kernel_names_no_language() -> None:
    """Outside the language folders, no string in `src/` is a language id.

    A language folder may name another language (JCL runs COBOL programs)."""
    ids = set(find_languages().languages)
    offenders = []
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC)
        if rel.parts[0] == "languages" and len(rel.parts) > 2:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        vocabulary = {
            id(c)
            for a in ast.walk(tree)
            if isinstance(a, ast.Assign)
            and any(getattr(t, "id", "").startswith("KNOWN_") for t in a.targets)
            for c in ast.walk(a)
        }
        for node in ast.walk(tree):
            if id(node) in vocabulary:  # unit and store kinds, not languages
                continue
            if isinstance(node, ast.Constant) and node.value in ids:
                offenders.append(f"{rel}:{node.lineno} {node.value!r}")
    assert offenders == []
