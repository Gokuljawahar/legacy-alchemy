"""Normalized parse model and the `LanguageParser` interface.

Parsers are deterministic: given the same source text they return the same
`ParsedFile`. They return names exactly as written (`callee_text`, import
targets, base classes). Turning those into edges between entities is the
resolver's job (T5), so each language parser stays small.

Every class here is a frozen dataclass with `to_dict` / `from_dict`, so parse
results can be stored as JSON and compared in tests.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, ClassVar, Literal, Protocol

EntityKind = Literal["module", "class", "function", "method"]
DependencyKind = Literal["internal", "stdlib", "third_party", "unknown"]

#: `CallSite.callee_text` for calls whose target is not a plain dotted name,
#: for example `handlers[name](x)` or `make()()`.
DYNAMIC_CALLEE = "<dynamic>"


@dataclass(frozen=True)
class Span:
    """A 1-based, inclusive line range in one file."""

    path: str
    start_line: int
    end_line: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "start_line": self.start_line,
            "end_line": self.end_line,
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> Span:
        return cls(d["path"], d["start_line"], d["end_line"])


@dataclass(frozen=True)
class Entity:
    """A module, class, function or method."""

    kind: EntityKind
    name: str
    qualified_name: str  # "pkg.mod.Class.method"
    span: Span
    parent: str | None  # qualified_name of the enclosing entity
    signature: str | None = None
    docstring: str | None = None
    decorators: tuple[str, ...] = ()
    bases: tuple[str, ...] = ()  # classes only, source text, unresolved

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "name": self.name,
            "qualified_name": self.qualified_name,
            "span": self.span.to_dict(),
            "parent": self.parent,
            "signature": self.signature,
            "docstring": self.docstring,
            "decorators": list(self.decorators),
            "bases": list(self.bases),
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> Entity:
        return cls(
            kind=d["kind"],
            name=d["name"],
            qualified_name=d["qualified_name"],
            span=Span.from_dict(d["span"]),
            parent=d["parent"],
            signature=d.get("signature"),
            docstring=d.get("docstring"),
            decorators=tuple(d.get("decorators", ())),
            bases=tuple(d.get("bases", ())),
        )


@dataclass(frozen=True)
class ImportRef:
    """One import statement (one per alias for `import a, b`).

    `import a.b as c`      -> target "a.b", names (), aliases (("a.b", "c"),)
    `from x.y import p, q` -> target "x.y", names ("p", "q"), level 0
    `from . import z`      -> target "",    names ("z",), level 1
    `from m import *`      -> target "m",   names ("*",)
    """

    source: str  # relative path of the importing file
    target: str
    names: tuple[str, ...]
    aliases: tuple[tuple[str, str], ...]  # (imported name or module, alias)
    level: int  # number of leading dots in a relative import
    line: int
    scope: str  # qualified_name of the entity containing the statement
    top_level: bool  # a direct statement of the module body (not in def/class/if/try)

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "target": self.target,
            "names": list(self.names),
            "aliases": [list(a) for a in self.aliases],
            "level": self.level,
            "line": self.line,
            "scope": self.scope,
            "top_level": self.top_level,
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> ImportRef:
        return cls(
            source=d["source"],
            target=d["target"],
            names=tuple(d["names"]),
            aliases=tuple((a[0], a[1]) for a in d["aliases"]),
            level=d["level"],
            line=d["line"],
            scope=d["scope"],
            top_level=d["top_level"],
        )


@dataclass(frozen=True)
class CallSite:
    caller: str  # qualified_name of the enclosing entity
    callee_text: str  # "helper", "self.save", "utils.fmt", or DYNAMIC_CALLEE
    line: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "caller": self.caller,
            "callee_text": self.callee_text,
            "line": self.line,
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> CallSite:
        return cls(d["caller"], d["callee_text"], d["line"])


@dataclass(frozen=True)
class Dependency:
    """A file's dependency on a top-level package or module name."""

    source_file: str
    target: str
    kind: DependencyKind

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_file": self.source_file,
            "target": self.target,
            "kind": self.kind,
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> Dependency:
        return cls(d["source_file"], d["target"], d["kind"])


@dataclass(frozen=True)
class Diagnostic:
    path: str
    line: int | None
    message: str

    def to_dict(self) -> dict[str, Any]:
        return {"path": self.path, "line": self.line, "message": self.message}

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> Diagnostic:
        return cls(d["path"], d["line"], d["message"])


@dataclass(frozen=True)
class ParsedFile:
    """The parse result for one source file.

    Parsers return `sha256=""`. The framework (`parse_bytes`) fills it from the
    file's bytes, so the hash always matches what the scanner computes.
    """

    path: str
    language: str
    lines: int
    sha256: str = ""
    entities: tuple[Entity, ...] = ()
    imports: tuple[ImportRef, ...] = ()
    calls: tuple[CallSite, ...] = ()
    diagnostics: tuple[Diagnostic, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "language": self.language,
            "lines": self.lines,
            "sha256": self.sha256,
            "entities": [e.to_dict() for e in self.entities],
            "imports": [i.to_dict() for i in self.imports],
            "calls": [c.to_dict() for c in self.calls],
            "diagnostics": [d.to_dict() for d in self.diagnostics],
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> ParsedFile:
        return cls(
            path=d["path"],
            language=d["language"],
            lines=d["lines"],
            sha256=d.get("sha256", ""),
            entities=tuple(Entity.from_dict(e) for e in d["entities"]),
            imports=tuple(ImportRef.from_dict(i) for i in d["imports"]),
            calls=tuple(CallSite.from_dict(c) for c in d["calls"]),
            diagnostics=tuple(Diagnostic.from_dict(x) for x in d["diagnostics"]),
        )


@dataclass(frozen=True)
class ParsedProject:
    root: str
    files: tuple[ParsedFile, ...] = ()
    dependencies: tuple[Dependency, ...] = ()
    #: languages that have source files but no registered parser
    unparsed_languages: tuple[str, ...] = ()
    parser_versions: Mapping[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "root": self.root,
            "files": [f.to_dict() for f in self.files],
            "dependencies": [d.to_dict() for d in self.dependencies],
            "unparsed_languages": list(self.unparsed_languages),
            "parser_versions": dict(sorted(self.parser_versions.items())),
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> ParsedProject:
        return cls(
            root=d["root"],
            files=tuple(ParsedFile.from_dict(f) for f in d["files"]),
            dependencies=tuple(Dependency.from_dict(x) for x in d["dependencies"]),
            unparsed_languages=tuple(d["unparsed_languages"]),
            parser_versions=dict(d["parser_versions"]),
        )


class LanguageParser(Protocol):
    """Contract every language parser implements.

    A parser is a stateless object. It must not read the file system, call a
    model, or use the network (R1.6): everything it needs is in its arguments.
    Class attributes:

    - `language`: lower-case language id, unique across parsers.
    - `extensions`: file suffixes it handles, each starting with a dot.
    - `version`: bump when output for the same input changes.
    """

    language: ClassVar[str]
    extensions: ClassVar[tuple[str, ...]]
    version: ClassVar[str]

    def parse_file(self, relative_path: str, source: str) -> ParsedFile:
        """Parse *source*, the text of *relative_path* (POSIX separators).

        Must not raise for malformed input. Report problems as `Diagnostic`s
        and return whatever could be extracted.
        """
        ...
