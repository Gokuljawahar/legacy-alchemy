"""Registry: discovery by dropping a module in, validation, conflicts."""

from __future__ import annotations

import sys
import textwrap
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from legacy_alchemy.parsers import registry as registry_module
from legacy_alchemy.parsers.base import ParsedFile
from legacy_alchemy.parsers.registry import (
    ParserRegistry,
    ParserRegistryError,
    all_parsers,
    default_registry,
    get_parser,
    get_parser_for,
    register,
)

PARSER_TEMPLATE = """
from legacy_alchemy.parsers.base import ParsedFile
from legacy_alchemy.parsers.registry import register

@register
class {cls}:
    language = "{language}"
    extensions = {extensions}
    version = "1"

    def parse_file(self, relative_path, source):
        return ParsedFile(path=relative_path, language="{language}", lines=1)
"""


def write_parser(
    pkg: Path, module: str, cls: str, language: str, exts: tuple[str, ...]
) -> None:
    (pkg / f"{module}.py").write_text(
        textwrap.dedent(PARSER_TEMPLATE).format(
            cls=cls, language=language, extensions=exts
        )
    )


@pytest.fixture
def plugin_package(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[str, Path]]:
    """An importable, empty package to hold drop-in parser modules."""
    name = f"plug_{abs(hash(str(tmp_path))) % 10**8}"
    pkg = tmp_path / name
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    monkeypatch.syspath_prepend(str(tmp_path))
    yield name, pkg
    for mod in [m for m in sys.modules if m == name or m.startswith(name + ".")]:
        del sys.modules[mod]


def isolated(package: str | None) -> ParserRegistry:
    return ParserRegistry(package=package, entry_point_group=None)


# --- default registry ---------------------------------------------------------


def test_default_registry_has_the_catalog_languages() -> None:
    parser = get_parser_for("app/prog.cbl")
    assert parser is not None and parser.language == "cobol"
    assert get_parser("cobol") is parser
    # Every catalog language with a query file gets a QueryDrivenParser
    # (task 6). `testlang` is the tests' own language, added by conftest.
    assert [p.language for p in all_parsers()] == [
        "cobol",
        "jcl",
        "powerbuilder",
        "testlang",
    ]
    assert get_parser_for("tool.py") is None  # Python is not a legacy language


def test_suffix_lookup_is_case_insensitive_and_exact() -> None:
    assert get_parser_for("A.CBL") is get_parser_for("a.cbl")
    assert get_parser_for("a.cblx") is None
    assert get_parser_for("Makefile") is None
    assert get_parser_for("script.js") is None


def test_default_registry_reports_no_load_errors() -> None:
    default_registry().discover()
    assert default_registry().load_errors == {}


# --- drop-in discovery --------------------------------------------------------


def test_dropping_a_module_into_the_package_registers_it(
    plugin_package: tuple[str, Path],
) -> None:
    name, pkg = plugin_package
    write_parser(pkg, "alpha", "AlphaParser", "alpha", (".alp", ".al"))
    reg = isolated(name)
    assert [p.language for p in reg.all_parsers()] == ["alpha"]
    assert reg.get_parser_for("x/y.alp") is reg.get_parser("alpha")
    assert reg.get_parser_for("x/y.AL") is reg.get_parser("alpha")


def test_underscore_modules_are_not_imported(plugin_package: tuple[str, Path]) -> None:
    name, pkg = plugin_package
    write_parser(pkg, "_hidden", "HiddenParser", "hidden", (".hid",))
    write_parser(pkg, "visible", "VisibleParser", "visible", (".vis",))
    reg = isolated(name)
    assert [p.language for p in reg.all_parsers()] == ["visible"]


def test_unmarked_classes_are_ignored(plugin_package: tuple[str, Path]) -> None:
    name, pkg = plugin_package
    (pkg / "plain.py").write_text(
        "class NotRegistered:\n    language='x'\n    extensions=('.x',)\n"
        "    version='1'\n"
        "    def parse_file(self, p, s): ...\n"
    )
    assert isolated(name).all_parsers() == []


def test_imported_marked_classes_are_not_adopted_from_other_modules(
    plugin_package: tuple[str, Path],
) -> None:
    """A module that merely imports a parser class must not register it twice."""
    name, pkg = plugin_package
    write_parser(pkg, "real", "RealParser", "real", (".real",))
    (pkg / "reexport.py").write_text(f"from {name}.real import RealParser\n")
    reg = isolated(name)
    assert [p.language for p in reg.all_parsers()] == ["real"]
    assert reg.load_errors == {}


def test_a_broken_module_is_reported_and_others_still_load(
    plugin_package: tuple[str, Path],
) -> None:
    name, pkg = plugin_package
    (pkg / "broken.py").write_text("import module_that_does_not_exist\n")
    write_parser(pkg, "good", "GoodParser", "good", (".good",))
    reg = isolated(name)
    assert [p.language for p in reg.all_parsers()] == ["good"]
    assert f"{name}.broken" in reg.load_errors
    assert "ModuleNotFoundError" in reg.load_errors[f"{name}.broken"]


def test_duplicate_extension_names_both_modules(
    plugin_package: tuple[str, Path],
) -> None:
    name, pkg = plugin_package
    write_parser(pkg, "first", "FirstParser", "first", (".dup",))
    write_parser(pkg, "second", "SecondParser", "second", (".dup",))
    with pytest.raises(ParserRegistryError) as err:
        isolated(name).all_parsers()
    message = str(err.value)
    assert ".dup" in message
    assert f"{name}.first.FirstParser" in message
    assert f"{name}.second.SecondParser" in message


def test_duplicate_language_is_an_error(plugin_package: tuple[str, Path]) -> None:
    name, pkg = plugin_package
    write_parser(pkg, "one", "OneParser", "same", (".one",))
    write_parser(pkg, "two", "TwoParser", "same", (".two",))
    with pytest.raises(ParserRegistryError, match="same"):
        isolated(name).all_parsers()


# --- explicit add -------------------------------------------------------------


class _Good:
    language = "good"
    extensions = (".gd",)
    version = "1"

    def parse_file(self, relative_path: str, source: str) -> ParsedFile:
        return ParsedFile(path=relative_path, language="good", lines=1)


def test_add_class_or_instance_and_idempotence() -> None:
    reg = isolated(None)
    first = reg.add(_Good)
    assert reg.add(_Good) is first
    assert reg.get_parser_for("a.gd") is first
    reg2 = isolated(None)
    instance = _Good()
    assert reg2.add(instance) is instance


@pytest.mark.parametrize(
    ("attrs", "needle"),
    [
        ({"language": "Upper"}, "language"),
        ({"language": ""}, "language"),
        ({"extensions": ()}, "extensions"),
        ({"extensions": (".ok", "bad")}, "extensions"),
        ({"extensions": ".gd"}, "extensions"),
        ({"version": 1}, "version"),
        ({"parse_file": None}, "parse_file"),
    ],
)
def test_invalid_parsers_are_rejected(attrs: dict[str, Any], needle: str) -> None:
    bad = type("Bad", (_Good,), attrs)
    with pytest.raises(ParserRegistryError, match=needle):
        isolated(None).add(bad)


# --- entry points -------------------------------------------------------------


class _EntryPoint:
    def __init__(
        self, name: str, obj: Any = None, error: Exception | None = None
    ) -> None:
        self.name, self._obj, self._error = name, obj, error

    def load(self) -> Any:
        if self._error:
            raise self._error
        return self._obj


def test_entry_point_may_name_a_class(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        registry_module.metadata,
        "entry_points",
        lambda group: [_EntryPoint("good", _Good)],
    )
    reg = ParserRegistry(package=None, entry_point_group="legacy_alchemy.parsers")
    assert [p.language for p in reg.all_parsers()] == ["good"]


def test_entry_point_may_name_a_module(
    plugin_package: tuple[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    import importlib

    name, pkg = plugin_package
    write_parser(pkg, "viaep", "ViaEpParser", "viaep", (".vep",))
    module = importlib.import_module(f"{name}.viaep")
    monkeypatch.setattr(
        registry_module.metadata,
        "entry_points",
        lambda group: [_EntryPoint("viaep", module)],
    )
    reg = ParserRegistry(package=None, entry_point_group="g")
    assert [p.language for p in reg.all_parsers()] == ["viaep"]


def test_failing_entry_point_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        registry_module.metadata,
        "entry_points",
        lambda group: [_EntryPoint("boom", error=ImportError("no grammar"))],
    )
    reg = ParserRegistry(package=None, entry_point_group="g")
    assert reg.all_parsers() == []
    assert "no grammar" in reg.load_errors["entry-point:boom"]


def test_register_decorator_only_marks_the_class() -> None:
    @register
    class Marked(_Good):
        language = "marked"
        extensions = (".mk",)

    assert get_parser_for("a.mk") is None  # not in the default registry
    assert isolated(None).add(Marked).language == "marked"


def test_subclass_of_a_registered_parser_is_not_auto_registered(
    plugin_package: tuple[str, Path],
) -> None:
    name, pkg = plugin_package
    write_parser(pkg, "base_parser", "BaseParser", "basel", (".bsl",))
    (pkg / "child.py").write_text(
        f"from {name}.base_parser import BaseParser\n"
        "class ChildParser(BaseParser):\n"
        "    language = 'child'\n"
        "    extensions = ('.chd',)\n"
    )
    assert [p.language for p in isolated(name).all_parsers()] == ["basel"]
