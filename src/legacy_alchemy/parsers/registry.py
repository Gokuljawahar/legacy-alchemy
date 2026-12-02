"""Parser registry: discovery by dropping a module into `parsers/languages/`.

A parser class opts in with the `@register` decorator. The decorator only marks
the class. A `ParserRegistry` finds marked classes by importing the modules of a
package (default: `legacy_alchemy.parsers.languages`) and the modules or classes
named by the `legacy_alchemy.parsers` entry-point group. Adding a language
therefore needs one new module and no edit to an existing file.

Marking instead of appending to a global list keeps import side effects out of
the registry, so tests can build isolated registries.
"""

from __future__ import annotations

import importlib
import inspect
import pkgutil
from importlib import metadata
from pathlib import PurePosixPath
from typing import Any, TypeVar, cast

from legacy_alchemy.parsers.base import LanguageParser

DEFAULT_PACKAGE = "legacy_alchemy.parsers.languages"
ENTRY_POINT_GROUP = "legacy_alchemy.parsers"
_MARKER = "__legacy_alchemy_parser__"

T = TypeVar("T")


class ParserRegistryError(Exception):
    """A parser is invalid or conflicts with another registered parser."""


def register(cls: type[T]) -> type[T]:
    """Mark *cls* as a language parser for discovery."""
    setattr(cls, _MARKER, True)
    return cls


def _is_marked(obj: object) -> bool:
    # Own attribute only: a subclass of a registered parser is not auto-registered.
    return inspect.isclass(obj) and vars(obj).get(_MARKER) is True


def _describe(obj: object) -> str:
    cls = obj if inspect.isclass(obj) else type(obj)
    return f"{cls.__module__}.{cls.__qualname__}"


def _validate(obj: Any) -> None:
    where = _describe(obj)
    language = getattr(obj, "language", None)
    if not isinstance(language, str) or not language or language != language.lower():
        raise ParserRegistryError(f"{where}: `language` must be a lower-case string")
    extensions = getattr(obj, "extensions", None)
    if (
        not isinstance(extensions, tuple)
        or not extensions
        or not all(
            isinstance(e, str) and e.startswith(".") and len(e) > 1 for e in extensions
        )
    ):
        raise ParserRegistryError(
            f"{where}: `extensions` must be a non-empty tuple of suffixes like '.py'"
        )
    if not isinstance(getattr(obj, "version", None), str):
        raise ParserRegistryError(f"{where}: `version` must be a string")
    if not callable(getattr(obj, "parse_file", None)):
        raise ParserRegistryError(
            f"{where}: missing `parse_file(relative_path, source)`"
        )


class ParserRegistry:
    def __init__(
        self,
        package: str | None = DEFAULT_PACKAGE,
        entry_point_group: str | None = ENTRY_POINT_GROUP,
    ) -> None:
        self._package = package
        self._group = entry_point_group
        self._by_language: dict[str, LanguageParser] = {}
        self._by_extension: dict[str, LanguageParser] = {}
        self._discovered = False
        #: module or entry-point name -> error text, for parsers that failed to load
        self.load_errors: dict[str, str] = {}

    # -- registration -------------------------------------------------------

    def add(self, parser: Any) -> LanguageParser:
        """Register a parser class or instance. Re-adding the same class is a no-op."""
        _validate(parser)
        instance = cast(LanguageParser, parser() if inspect.isclass(parser) else parser)
        language = instance.language
        existing = self._by_language.get(language)
        if existing is not None:
            if type(existing) is type(instance):
                return existing
            raise ParserRegistryError(
                f"Language {language!r} is claimed by both {_describe(existing)} "
                f"and {_describe(instance)}"
            )
        for ext in instance.extensions:
            owner = self._by_extension.get(ext)
            if owner is not None:
                raise ParserRegistryError(
                    f"Extension {ext!r} is claimed by both {_describe(owner)} "
                    f"and {_describe(instance)}"
                )
        self._by_language[language] = instance
        for ext in instance.extensions:
            self._by_extension[ext] = instance
        return instance

    # -- discovery ----------------------------------------------------------

    def discover(self) -> None:
        """Import the parser package and entry points once. Safe to call repeatedly."""
        if self._discovered:
            return
        self._discovered = True
        if self._package:
            self._discover_package(self._package)
        if self._group:
            self._discover_entry_points(self._group)

    def _discover_package(self, package: str) -> None:
        pkg = importlib.import_module(package)
        for info in sorted(pkgutil.iter_modules(pkg.__path__), key=lambda i: i.name):
            if info.name.startswith("_"):
                continue
            name = f"{package}.{info.name}"
            try:
                module = importlib.import_module(name)
            except Exception as exc:  # a broken plugin must not break the others
                self.load_errors[name] = f"{type(exc).__name__}: {exc}"
                continue
            self._add_marked_from(module, name)

    def _discover_entry_points(self, group: str) -> None:
        for ep in sorted(metadata.entry_points(group=group), key=lambda e: e.name):
            try:
                obj = ep.load()
            except Exception as exc:
                self.load_errors[f"entry-point:{ep.name}"] = (
                    f"{type(exc).__name__}: {exc}"
                )
                continue
            if inspect.ismodule(obj):
                self._add_marked_from(obj, ep.name)
            else:
                self.add(obj)

    def _add_marked_from(self, module: Any, label: str) -> None:
        for _, obj in sorted(vars(module).items()):
            if _is_marked(obj) and obj.__module__ == module.__name__:
                try:
                    self.add(obj)
                except ParserRegistryError as exc:
                    self.load_errors[label] = str(exc)
                    raise

    # -- lookup -------------------------------------------------------------

    def get_parser(self, language: str) -> LanguageParser | None:
        self.discover()
        return self._by_language.get(language)

    def get_parser_for(self, path: str) -> LanguageParser | None:
        """The parser for *path*'s suffix (case-insensitive), or None."""
        self.discover()
        return self._by_extension.get(PurePosixPath(path).suffix.lower())

    def all_parsers(self) -> list[LanguageParser]:
        self.discover()
        return [self._by_language[k] for k in sorted(self._by_language)]


_default = ParserRegistry()


def default_registry() -> ParserRegistry:
    return _default


def get_parser_for(path: str) -> LanguageParser | None:
    return _default.get_parser_for(path)


def get_parser(language: str) -> LanguageParser | None:
    return _default.get_parser(language)


def all_parsers() -> list[LanguageParser]:
    return _default.all_parsers()
