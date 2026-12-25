"""The parse model every language produces (ARCHITECTURE.md section 4).

A parser turns one file into a `ParsedFile` of facts, with names exactly as
written. It does not decide what a name refers to: the resolver turns facts
into edges labelled `exact`, `heuristic` or `unresolved` (task 7).

The types extend `parsers/base.py` without changing what Python produces:

- `Unit.kind` is an open string, so a language adds kinds through its query
  file. `KNOWN_UNIT_KINDS` documents the ones in use.
- A call carries its `scope` (where the target may live) and its `form` (how
  the target is written), so `PERFORM P`, `CALL 'PGM'`, `CALL WS-PGM` and
  `obj.method()` are all a `CallSite`.
- `Include`, `DataAccess` and `ValueBinding` are new fact lists.
- `Unit.bases` holds ancestors for any language (Python classes, PowerBuilder
  `from w_sheet`).

Fields added here are omitted from `to_dict()` while they hold their default,
so stored and expected JSON from before stays identical. `from_dict()` accepts
both forms.

Pure module: standard library only, no I/O.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, TypeVar

# ---------------------------------------------------------------------------
# Vocabulary
# ---------------------------------------------------------------------------

#: A unit of code. Open: languages define their own kinds. Kinds in use:
KNOWN_UNIT_KINDS = frozenset(
    {
        # Python
        "module",
        "class",
        "function",
        "method",
        # COBOL
        "program",
        "section",
        "paragraph",
        "file",  # SELECT ... ASSIGN TO: a file the program declares
        # PowerBuilder
        "object",  # global type w_main from window
        "control",  # type cb_ok from commandbutton within w_main
        "event",
        # Others named in the architecture
        "copybook",
        "job",
        "step",
        "procedure",
        "subroutine",
        "package",
    }
)
UnitKind = str

#: Where a call target may be.
#: - "local":   only in this file or program (COBOL PERFORM, RPG EXSR)
#: - "program": another program or object, by name (COBOL CALL, CICS LINK,
#:              PowerBuilder Open(w_x))
#: - "any":     this file first, then the project (Python calls, PowerBuilder
#:              method calls)
CallScope = Literal["local", "program", "any"]
CALL_SCOPES: tuple[CallScope, ...] = ("local", "program", "any")

#: How a target is written, which decides how it can be resolved.
#: - "name":     an identifier or dotted name (`helper`, `self.save`, `P-100`)
#: - "literal":  a string constant (`CALL 'PGMX'`, `TriggerEvent("ue_save")`)
#: - "variable": a data item whose value names the target (`CALL WS-PGM`,
#:               `DATASET(WS-FILE)`); see `ValueBinding`
#: - "dynamic":  not statically known (`handlers[k]()`); text is DYNAMIC_CALLEE
TargetForm = Literal["name", "literal", "variable", "dynamic"]
TARGET_FORMS: tuple[TargetForm, ...] = ("name", "literal", "variable", "dynamic")

#: What a statement does to a data store.
DataOp = Literal["read", "write", "update", "delete", "access"]
DATA_OPS: tuple[DataOp, ...] = ("read", "write", "update", "delete", "access")

#: A data store kind. Open, like unit kinds. Kinds in use ("none": the name
#: stands for no store, as in JCL `//REPORT DD DUMMY`):
KNOWN_DATA_STORE_KINDS = frozenset(
    {"table", "file", "dataset", "queue", "screen", "datawindow", "transaction"}
    | {"none"}
)
DataStoreKind = str

#: `CallSite.callee_text` for calls whose target is not a plain dotted name,
#: for example `handlers[name](x)` or `make()()`.
DYNAMIC_CALLEE = "<dynamic>"

Severity = Literal["error", "warning"]
ParseStatus = Literal["complete", "partial"]

#: Backward-compatible name used by `parsers/base.py` and the Python parser.
EntityKind = UnitKind

# ---------------------------------------------------------------------------
# Serialisation helpers
# ---------------------------------------------------------------------------

_T = TypeVar("_T")


def _put(out: dict[str, Any], key: str, value: Any, default: Any) -> None:
    """Add *key* unless *value* is the default of a field added in core/model."""
    if value != default:
        out[key] = value


def _items(d: Mapping[str, Any], key: str, load: Callable[[Any], _T]) -> tuple[_T, ...]:
    return tuple(load(x) for x in d.get(key, ()))


# ---------------------------------------------------------------------------
# Facts
# ---------------------------------------------------------------------------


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
class Unit:
    """A named unit of code: program, paragraph, class, method, event ...

    `name` and `qualified_name` are the identity. For a case-insensitive
    language they are case-folded, and `spelling` keeps the name as written.
    `parent` is the qualified name of the enclosing unit, which is the
    CONTAINS edge (program -> paragraph, window -> control -> event).
    """

    kind: UnitKind
    name: str
    qualified_name: str  # "pkg.mod.Class.method", "CBACT01C.1000-READ"
    span: Span
    parent: str | None
    signature: str | None = None
    docstring: str | None = None
    decorators: tuple[str, ...] = ()
    bases: tuple[str, ...] = ()  # ancestors as written, unresolved
    spelling: str | None = None  # original name when it differs from `name`
    #: declared parameter types, in order (`("long", "string[]")`), or None when
    #: the parser does not report them; lets the resolver tell overloads apart
    parameters: tuple[str, ...] | None = None
    #: what programs in other languages call it: TRANFILE for COBOL
    #: `SELECT TRAN-FILE ASSIGN TO TRANFILE`; see `DataAccess.external`
    external: str | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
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
        _put(out, "spelling", self.spelling, None)
        if self.parameters is not None:
            out["parameters"] = list(self.parameters)
        _put(out, "external", self.external, None)
        return out

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> Unit:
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
            spelling=d.get("spelling"),
            parameters=(
                tuple(d["parameters"]) if d.get("parameters") is not None else None
            ),
            external=d.get("external"),
        )


#: Backward-compatible name used by `parsers/base.py` and the resolver.
Entity = Unit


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
    scope: str  # qualified_name of the unit containing the statement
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
    """A transfer of control written in the source.

    `PERFORM 1000-READ`      -> callee_text "1000-READ", scope "local", form "name"
    `CALL 'CBACT02C'`        -> callee_text "CBACT02C", scope "program",
                                form "literal"
    `CALL WS-PGM`            -> callee_text "WS-PGM", scope "program",
                                form "variable"
    `Open(w_detail)`         -> callee_text "w_detail", scope "program"
    `TriggerEvent("ue_save")`-> callee_text "ue_save", form "literal"
    `self.save()` (Python)   -> callee_text "self.save", scope "any", form "name"
    """

    caller: str  # qualified_name of the enclosing unit
    callee_text: str  # target as written (quotes removed), or DYNAMIC_CALLEE
    line: int
    scope: CallScope = "any"
    form: TargetForm = "name"
    qualifier: str | None = None  # `super`, `w_sheet` in `call w_sheet::resize`
    arg_count: int | None = None  # arguments passed, when the parser counts them
    # written as an event call: PowerScript `this.Event ue_x()` or
    # `call super::ue_x`; other PowerScript calls reach functions only
    names_event: bool = False

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "caller": self.caller,
            "callee_text": self.callee_text,
            "line": self.line,
        }
        _put(out, "scope", self.scope, "any")
        _put(out, "form", self.form, "name")
        _put(out, "qualifier", self.qualifier, None)
        _put(out, "arg_count", self.arg_count, None)
        _put(out, "names_event", self.names_event, False)
        return out

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> CallSite:
        return cls(
            d["caller"],
            d["callee_text"],
            d["line"],
            scope=d.get("scope", "any"),
            form=d.get("form", "name"),
            qualifier=d.get("qualifier"),
            arg_count=d.get("arg_count"),
            names_event=d.get("names_event", False),
        )


@dataclass(frozen=True)
class Include:
    """A textual include: COBOL `COPY CUSTREC`, `EXEC SQL INCLUDE SQLCA`."""

    scope: str  # qualified_name of the enclosing unit
    target: str  # member name as written
    line: int
    form: TargetForm = "name"

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "scope": self.scope,
            "target": self.target,
            "line": self.line,
        }
        _put(out, "form", self.form, "name")
        return out

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> Include:
        return cls(d["scope"], d["target"], d["line"], form=d.get("form", "name"))


@dataclass(frozen=True)
class DataStore:
    """Something a program reads or writes: a table, file, queue, screen ..."""

    kind: DataStoreKind
    name: str  # as written; case-folded for case-insensitive languages
    #: SQL schema in `FROM PROD.ACCOUNT`; for a store that only one program
    #: knows (a COBOL file), that program
    qualifier: str | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"kind": self.kind, "name": self.name}
        _put(out, "qualifier", self.qualifier, None)
        return out

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> DataStore:
        return cls(d["kind"], d["name"], qualifier=d.get("qualifier"))


@dataclass(frozen=True)
class DataAccess:
    """Use of a data store by a unit: the ACCESSES edge before resolution.

    `EXEC SQL SELECT ... FROM ACCOUNT` -> store table ACCOUNT, op "read"
    `EXEC CICS READ DATASET('ACCTDAT')`-> store file ACCTDAT, op "read",
                                          form "literal"
    `dw_1.DataObject = "d_customer"`   -> store datawindow d_customer, "access"
    `REWRITE ACCT-REC`                 -> store file ACCT-FILE of its program,
                                          "update", record ACCT-REC
    """

    scope: str  # qualified_name of the enclosing unit
    store: DataStore
    op: DataOp
    line: int
    form: TargetForm = "name"
    #: the name as written, when the store was looked up in the declarations of
    #: the program. Form "dynamic": it is not declared where it could be read
    record: str | None = None
    #: the name under which the unit gives the store to the programs it runs:
    #: TRANFILE for JCL `//TRANFILE DD DSN=PROD.TRANS`; see `Unit.external`
    external: str | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "scope": self.scope,
            "store": self.store.to_dict(),
            "op": self.op,
            "line": self.line,
        }
        _put(out, "form", self.form, "name")
        _put(out, "record", self.record, None)
        _put(out, "external", self.external, None)
        return out

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> DataAccess:
        return cls(
            d["scope"],
            DataStore.from_dict(d["store"]),
            d["op"],
            d["line"],
            form=d.get("form", "name"),
            record=d.get("record"),
            external=d.get("external"),
        )


@dataclass(frozen=True)
class ValueBinding:
    """A data item getting a value, so a `variable` target can be resolved.

    `01 WS-PGM PIC X(8) VALUE 'CBACT02C'` -> name WS-PGM, value "CBACT02C",
                                             initial True
    `MOVE 'CBACT03C' TO WS-PGM`           -> value "CBACT03C", initial False
    `MOVE WS-OTHER TO WS-PGM`             -> value None (not a constant)

    The resolver may treat a variable as a constant only when it has exactly
    one binding, that binding is initial, and its value is not None.
    """

    scope: str  # qualified_name of the unit that declares or assigns it
    name: str
    value: str | None
    line: int
    initial: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "scope": self.scope,
            "name": self.name,
            "value": self.value,
            "line": self.line,
            "initial": self.initial,
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> ValueBinding:
        return cls(d["scope"], d["name"], d["value"], d["line"], d["initial"])


@dataclass(frozen=True)
class Diagnostic:
    """A parse problem. Any "error" makes the file partial (R2.3)."""

    path: str
    line: int | None
    message: str
    severity: Severity = "error"

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "path": self.path,
            "line": self.line,
            "message": self.message,
        }
        _put(out, "severity", self.severity, "error")
        return out

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> Diagnostic:
        return cls(
            d["path"], d["line"], d["message"], severity=d.get("severity", "error")
        )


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
    entities: tuple[Unit, ...] = ()
    imports: tuple[ImportRef, ...] = ()
    calls: tuple[CallSite, ...] = ()
    diagnostics: tuple[Diagnostic, ...] = ()
    includes: tuple[Include, ...] = ()
    data_accesses: tuple[DataAccess, ...] = ()
    bindings: tuple[ValueBinding, ...] = ()

    @property
    def units(self) -> tuple[Unit, ...]:
        return self.entities

    @property
    def status(self) -> ParseStatus:
        """ "partial" when any error diagnostic exists: symbols may be missing,
        and a missing symbol is unknown, not absent (R2.3)."""
        if any(d.severity == "error" for d in self.diagnostics):
            return "partial"
        return "complete"

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "path": self.path,
            "language": self.language,
            "lines": self.lines,
            "sha256": self.sha256,
            "entities": [e.to_dict() for e in self.entities],
            "imports": [i.to_dict() for i in self.imports],
            "calls": [c.to_dict() for c in self.calls],
            "diagnostics": [d.to_dict() for d in self.diagnostics],
        }
        _put(out, "includes", [i.to_dict() for i in self.includes], [])
        _put(out, "data_accesses", [a.to_dict() for a in self.data_accesses], [])
        _put(out, "bindings", [b.to_dict() for b in self.bindings], [])
        return out

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> ParsedFile:
        return cls(
            path=d["path"],
            language=d["language"],
            lines=d["lines"],
            sha256=d.get("sha256", ""),
            entities=_items(d, "entities", Unit.from_dict),
            imports=_items(d, "imports", ImportRef.from_dict),
            calls=_items(d, "calls", CallSite.from_dict),
            diagnostics=_items(d, "diagnostics", Diagnostic.from_dict),
            includes=_items(d, "includes", Include.from_dict),
            data_accesses=_items(d, "data_accesses", DataAccess.from_dict),
            bindings=_items(d, "bindings", ValueBinding.from_dict),
        )


@dataclass(frozen=True)
class ParsedProject:
    """Parser output for a directory: files only.

    Dependencies are not part of it. Whether an import is internal, standard
    library or third party depends on resolving it against the whole project,
    which is the resolver's job.
    """

    root: str
    files: tuple[ParsedFile, ...] = ()
    #: languages that have source files but no registered parser
    unparsed_languages: tuple[str, ...] = ()
    parser_versions: Mapping[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "root": self.root,
            "files": [f.to_dict() for f in self.files],
            "unparsed_languages": list(self.unparsed_languages),
            "parser_versions": dict(sorted(self.parser_versions.items())),
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> ParsedProject:
        return cls(
            root=d["root"],
            files=tuple(ParsedFile.from_dict(f) for f in d["files"]),
            unparsed_languages=tuple(d["unparsed_languages"]),
            parser_versions=dict(d["parser_versions"]),
        )


class LanguageParser(Protocol):
    """Contract every language parser implements.

    A parser is a stateless object. It must not read the file system, call a
    model, or use the network: everything it needs is in its arguments.

    Attributes:
    - `language`: lower-case language id, unique across parsers.
    - `extensions`: lower-case file suffixes it handles, each starting with a dot.
    - `version`: changes when output for the same input changes.
    """

    language: str
    extensions: tuple[str, ...]
    version: str

    def parse_file(self, relative_path: str, source: str) -> ParsedFile:
        """Parse *source*, the text of *relative_path* (POSIX separators).

        Must not raise for malformed input. Report problems as `Diagnostic`s
        and return whatever could be extracted.
        """
        ...
