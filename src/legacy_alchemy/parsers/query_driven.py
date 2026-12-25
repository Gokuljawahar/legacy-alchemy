"""One parser for every tree-sitter language, driven by its query file.

The grammar turns source into a syntax tree; the language's `query.scm` says
which nodes are units, calls, includes, data accesses and constants. This
module runs the query and turns the captures into `core.model` facts. It holds
no language-specific code.

Capture names:

  @definition.<kind> + @name        a unit of code; <kind> is the Unit.kind
  @definition.<kind>.header + @name a unit whose body is the following siblings
                                    (COBOL paragraphs, PowerBuilder controls);
                                    it ends before the next header of the same
                                    or an outer kind (outer = earlier pattern)
  @definition.<kind>.end            a statement that closes the open <kind>
                                    header (JCL PEND); it ends inner headers too
  @reference.call[.<scope>] + @name call; scope = local | program | any
  @reference.include + @name        textual include (COPY, SQL INCLUDE)
  @reference.inherit + @name        ancestor of the enclosing unit (Unit.bases)
  @reference.data.<kind>.<op> + @name
                                    data access; op = read | write | update |
                                    delete | access
  @reference.data.<kind>.<op>.local a store that only this program knows: the
                                    program becomes its qualifier
  @reference.data.<kind>.<op>.record
                                    @name is a record; its store is the
                                    @store.header above the record's declaration
  @store.header + @name             a store declaration that following siblings
                                    belong to (COBOL FD)
  @store.record + @name             a record of the store above it
  @store.break                      from here to the next header, the store of a
                                    record is not certain
  @store.end                        another program may start here: declarations
                                    before it do not count after it
  @external                         on a definition or a data access: what
                                    programs in other languages call the store
                                    (COBOL ASSIGN TO, the name of a JCL DD)
  @reference.data.sql.<op> + @name  SQL text; tables are taken from it
  @qualifier                        schema or object before the name
  @variable                         on the @name node: the target is a data
                                    item whose value names it (CALL WS-PGM)
  @constant.name [+ @constant.value] an initial value (COBOL VALUE 'X');
                                    without a value: it is not known
  @arguments [+ @argument]          on a call: its argument list, and each
                                    argument; gives CallSite.arg_count
  @names_event                      on a call: it is written as an event call
                                    (PowerScript `Event` keyword, `CALL`)
  @owner                            on a definition: the header unit it belongs
                                    to, by name, instead of the one around it
                                    (PowerBuilder `on m_new.create`); when the
                                    file declares no such unit, the unit gets no
                                    owner and a warning
  @parameters [+ @parameter.type]   on a definition: its parameter list, and
                                    each parameter's type; gives
                                    Unit.parameters (to tell overloads apart)
  @binding.target [+ @binding.value] a statement that may change a data item;
                                    value only when it is a literal (MOVE 'X')
  @module.name                      ignored: the program or object unit
                                    already carries the name
  @_anything                        helper for predicates, ignored

`(#set! name.part "<regex>")` in a pattern: the names are not the text of @name
but what the group of the regex finds in it, for text that the grammar does not
take apart. Each match may hold several names (`USING IN-A IN-B`), and there may
be several matches. `external.part` does the same for @external, first name only.

Names are normalised (quotes and a trailing period removed, upper-cased for
case-insensitive languages); `Unit.spelling` keeps the text as written.
A target written as a string literal gets form "literal".

Every file gets a `module` unit for the whole file, whose qualified name is
the file's path. References outside any other unit belong to it.
"""

from __future__ import annotations

import re
from bisect import bisect
from collections.abc import Iterator
from dataclasses import dataclass, replace
from pathlib import PurePosixPath
from typing import Any, ClassVar

from tree_sitter import Node, Query, QueryCursor

from legacy_alchemy import grammars
from legacy_alchemy.core.model import (
    CallScope,
    CallSite,
    DataAccess,
    DataOp,
    DataStore,
    Diagnostic,
    Include,
    ParsedFile,
    Span,
    TargetForm,
    Unit,
    ValueBinding,
)
from legacy_alchemy.languages import Language

#: More syntax errors than this in one file are summarised in one diagnostic.
MAX_ERROR_DIAGNOSTICS = 20

_QUOTES = "'\"`"


def normalise(text: str, case_insensitive: bool) -> str:
    s = text.strip().strip(_QUOTES).strip().rstrip(".").strip()
    return s.upper() if case_insensitive else s


def _spelling(text: str) -> str:
    return text.strip().strip(_QUOTES).strip().rstrip(".").strip()


def _text(node: Node) -> str:
    return (node.text or b"").decode("utf-8", errors="replace")


def _names(node: Node, part: str | None) -> Iterator[tuple[str, int]]:
    """(name, line) in *node*: its text, or what the regex *part* finds in it."""
    text, line = _text(node), node.start_point[0] + 1
    if part is None:
        yield text, line
        return
    for found in re.finditer(part, text):
        for name in re.finditer(r"[^\s,]+", found[1]):
            before = found.start(1) + name.start()
            yield name[0], line + text.count("\n", 0, before)


def _is_literal(node: Node) -> bool:
    """True for a string constant or the content inside one."""
    for n in (node, node.parent):
        if n is not None and "string" in n.type:
            return True
    return _text(node)[:1] in _QUOTES and len(_text(node)) > 1


# ---------------------------------------------------------------------------
# SQL tables, read with sqlglot (ARCHITECTURE.md section 12)
# ---------------------------------------------------------------------------

#: The keyword the grammar leaves out of the SQL text, by statement op.
_SQL_KEYWORD = {
    "read": "SELECT",
    "write": "INSERT",
    "update": "UPDATE",
    "delete": "DELETE",
}
#: `:WS-ID`, `:ll_count`, `:name:indicator`, `:name INDICATOR :indicator`
_HOST_VARIABLE = r":([A-Za-z_][\w$#-]*)(\s*(?:INDICATOR\s*)?:[A-Za-z_][\w$#-]*)?"
_HOST_VARIABLE_RE = re.compile(_HOST_VARIABLE, re.I)
#: PowerScript ends embedded SQL with `USING <transaction object>`; not SQL
_USING_TRANSACTION = re.compile(r"\bUSING\s+[A-Za-z_][\w$#]*\s*;?\s*\Z", re.I)
#: DB2 isolation clause at the end; no sqlglot dialect reads it
_ISOLATION = re.compile(r"\bWITH\s+(?:UR|CS|RS|RR)\s*;?\s*\Z", re.I)
#: SELECT ... INTO :a, :b FROM: the targets are host variables, not tables
_SELECT_INTO = re.compile(
    r"\bINTO\b\s*" + _HOST_VARIABLE + r"(?:\s*,\s*" + _HOST_VARIABLE + r")*", re.I
)
#: old outer-join operators; no sqlglot dialect reads them
_OLD_OUTER_JOIN = re.compile(r"\*=|=\*")
_SQL_STRING = re.compile(r"'(?:[^']|'')*'")
_SQL_WORD = re.compile(r"[A-Za-z_][\w$#@]*")
_FROM = re.compile(r"\bFROM\b", re.I)
#: tried in order; T-SQL reads TOP, (NOLOCK) and names such as emp#1
_SQL_DIALECTS: tuple[str | None, ...] = (None, "tsql")


@dataclass(frozen=True)
class SqlTables:
    """The tables in one embedded statement: (table, op, line offset within
    the text). `error` says why none could be read; `tables` is then empty,
    since a table that was not read is not guessed."""

    tables: tuple[tuple[str, str, int], ...] = ()
    error: str | None = None


def _blank(text: str, m: re.Match[str]) -> str:
    """*text* with the match replaced by spaces, newlines kept."""
    gap = re.sub(r"[^\n]", " ", m.group(0))
    return text[: m.start()] + gap + text[m.end() :]


def _outside_strings(text: str, rx: re.Pattern[str], repl: Any) -> str:
    """`rx.sub(repl, ...)` on the parts of *text* outside string literals."""
    out: list[str] = []
    last = 0
    for m in _SQL_STRING.finditer(text):
        out.append(rx.sub(repl, text[last : m.start()]))
        out.append(m.group(0))
        last = m.end()
    out.append(rx.sub(repl, text[last:]))
    return "".join(out)


def _prepare(sql: str, statement_op: str) -> tuple[str, set[str], bool]:
    """The statement as sqlglot should read it, the placeholder names, and
    whether it must name a table (a SELECT with FROM, or an INSERT).

    Only line breaks are kept: line offsets are all the caller uses. Each host
    variable becomes a name that is no word of the statement, so it can never
    be taken for a table that is really there."""
    text = f"{_SQL_KEYWORD.get(statement_op, 'SELECT')} {sql}"
    for rx in (_USING_TRANSACTION, _ISOLATION):
        if m := rx.search(text):
            text = _blank(text, m)
    if statement_op == "read":
        for m in reversed(list(_SELECT_INTO.finditer(text))):
            text = _blank(text, m)
    words = {w.upper() for w in _SQL_WORD.findall(_SQL_STRING.sub("", text))}
    placeholders: set[str] = set()

    def placeholder(m: re.Match[str]) -> str:
        n = len(placeholders) + 1
        while f"HV{n}" in words or f"HV{n}" in placeholders:
            n += 1
        placeholders.add(f"HV{n}")
        return f"hv{n}" + "\n" * m.group(0).count("\n")

    text = _outside_strings(text, _HOST_VARIABLE_RE, placeholder)
    text = _outside_strings(text, _OLD_OUTER_JOIN, "=")
    needs_table = statement_op == "write" or (
        statement_op == "read" and bool(_FROM.search(_SQL_STRING.sub("''", text)))
    )
    return text, placeholders, needs_table


def _read_tables(
    trees: list[Any], statement_op: str, placeholders: set[str]
) -> tuple[list[tuple[str, str, int]], bool, bool]:
    """(tables, a table had no name, a table was named by a host variable)."""
    from sqlglot import exp

    out: list[tuple[str, str, int]] = []
    nameless = by_variable = False
    for tree in trees:
        ctes = {c.alias_or_name.upper() for c in tree.find_all(exp.CTE)}
        target = (
            tree.this
            if isinstance(tree, exp.Insert | exp.Update | exp.Delete)
            else None
        )
        if isinstance(target, exp.Schema):  # INSERT INTO t (a, b)
            target = target.this
        for table in tree.find_all(exp.Table):
            if table.find_ancestor(exp.Into) is not None:
                continue
            name = table.name
            if not name:
                nameless = True
                continue
            if name.upper() in placeholders:
                by_variable = True  # named by a host variable: not known
                continue
            if not table.db and name.upper() in ctes:
                continue
            op = statement_op if table is target else "read"
            full = f"{table.db}.{name}" if table.db else name
            line = int(table.this.meta.get("line", 1)) - 1
            out.append((full, op, line))
    return list(dict.fromkeys(out)), nameless, by_variable


def sql_tables(sql: str, statement_op: str) -> SqlTables:
    """Tables named in embedded SQL. *sql* is the statement without its first
    keyword, as the grammar captures it; *statement_op* is read, write, update
    or delete.

    Before parsing, a trailing PowerScript `USING <transaction>` and DB2
    `WITH UR|CS|RS|RR` are removed, `SELECT ... INTO :x` targets are removed,
    host variables become placeholders, and old outer joins (`*=`, `=*`)
    become `=` outside strings; none of this changes which tables are named.
    The default dialect is tried, then T-SQL when it fails or gives a table
    without a name. In INSERT, UPDATE and DELETE the target gets the
    statement's op; every other table is read. CTE names are not tables.

    No table is guessed: a statement no dialect reads, or a SELECT with FROM
    or an INSERT that names no table (except through a host variable), gives
    an error and no tables.
    """
    import sqlglot  # only here: importing it costs about 0.4 s
    import sqlglot.errors
    from sqlglot import exp

    text, placeholders, needs_table = _prepare(sql, statement_op)
    problems: list[str] = []
    for dialect in _SQL_DIALECTS:
        label = dialect or "default"
        try:
            trees = [t for t in sqlglot.parse(text, read=dialect) if t is not None]
        except (sqlglot.errors.ParseError, sqlglot.errors.TokenError) as exc:
            first = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
            problems.append(f"sqlglot could not parse it ({label}): {first}")
            continue
        if not trees or any(isinstance(t, exp.Command) for t in trees):
            problems.append(f"sqlglot read it only as an unparsed command ({label})")
            continue
        found, nameless, by_variable = _read_tables(trees, statement_op, placeholders)
        if nameless:
            problems.append(f"sqlglot found a table with no name ({label})")
            continue
        if needs_table and not found and not by_variable:
            problems.append(f"sqlglot found no table ({label})")
            continue
        return SqlTables(tuple(found))
    return SqlTables(error="; ".join(problems))


# ---------------------------------------------------------------------------
# Intermediate records (byte positions are needed until scopes are known)
# ---------------------------------------------------------------------------


@dataclass
class _Def:
    params_id: int | None
    start: int
    end: int
    kind: str
    name: str
    spelling: str
    start_line: int
    end_line: int
    owner: str | None = None  # @owner: the unit it belongs to, by name
    header: bool = False  # from a @definition.<kind>.header
    external: str | None = None


@dataclass
class _Ref:
    byte: int
    kind: str  # call | include | inherit | data | binding
    target: str
    line: int
    form: TargetForm = "name"
    scope: CallScope = "any"
    qualifier: str | None = None
    store_kind: str = ""
    op: DataOp = "access"
    value: str | None = None
    initial: bool = True
    args_id: int | None = None  # the @arguments node, to count arguments
    names_event: bool = False
    lookup: str = ""  # local | record: how to find the store
    external: str | None = None


@dataclass(frozen=True)
class _Mark:
    """A @store.<kind>: where stores and their records are declared."""

    byte: int
    kind: str  # header | record | break | end
    name: str = ""


_CALL_SCOPES: dict[str, CallScope] = {
    "local": "local",
    "program": "program",
    "any": "any",
}
_DATA_OPS: dict[str, DataOp] = {
    "read": "read",
    "write": "write",
    "update": "update",
    "delete": "delete",
    "access": "access",
}


class QueryDrivenParser:
    """Parser for one language that has a grammar and a query file.

    The grammar and query are loaded when the parser is created, so
    `parse_file` reads nothing but its arguments.
    """

    #: the engine; the language's own version is added, so a changed query or
    #: language.toml parses files again (7: SQL retries; 8: records; 9: @external)
    ENGINE_VERSION: ClassVar[str] = "9"

    def __init__(self, spec: Language) -> None:
        self._spec = spec
        self.language = spec.id
        self.extensions = spec.extensions
        self.version = f"{self.ENGINE_VERSION}-{spec.version}"
        self._parser: Any = None
        self._query: Query | None = None
        pattern = spec.blank_leading_lines
        self._leading = re.compile(pattern) if pattern else None
        self.load_error = ""
        self._load()

    # -- loading ------------------------------------------------------------

    def _load(self) -> None:
        spec = self._spec
        if self._query is not None:
            return
        if spec.grammar is None or not spec.query:
            self.load_error = f"{spec.id} has no grammar or no query.scm"
            return
        try:
            if not grammars.is_built(spec.grammar):
                self.load_error = (
                    f"grammar {spec.grammar.id!r} is not built; run "
                    f"`legacy-alchemy grammars build {spec.id}`"
                )
                return
            self._parser = grammars.parser_for(spec.grammar)
            self._query = Query(grammars.load_language(spec.grammar), spec.query)
            self.load_error = ""
        except Exception as exc:  # grammar or query broken: report, never raise
            self.load_error = f"{type(exc).__name__}: {exc}"

    @property
    def available(self) -> bool:
        return self._query is not None

    # -- parsing ------------------------------------------------------------

    def parse_file(self, relative_path: str, source: str) -> ParsedFile:
        lines = source.count("\n") + 1
        module = Unit(
            kind="module",
            name=PurePosixPath(relative_path).stem,
            qualified_name=relative_path,
            span=Span(relative_path, 1, lines),
            parent=None,
        )
        base = ParsedFile(
            path=relative_path,
            language=self.language,
            lines=lines,
            entities=(module,),
        )
        self._load()
        if self._query is None or self._parser is None:
            return replace(
                base,
                diagnostics=(Diagnostic(relative_path, None, self.load_error),),
            )
        try:
            text = _blank_leading(source, self._leading)
            return self._extract(base, module, text.encode("utf-8"))
        except Exception as exc:  # malformed input must not raise
            return replace(
                base,
                diagnostics=(
                    Diagnostic(relative_path, None, f"{type(exc).__name__}: {exc}"),
                ),
            )

    def _matches(
        self, root: Node
    ) -> Iterator[tuple[int, dict[str, list[Node]], str, int, str | None]]:
        """(pattern, captures, name, line of the name, outside name) for every
        name of every match."""
        assert self._query is not None
        for pattern, caps in QueryCursor(self._query).matches(root):
            settings = self._query.pattern_settings(pattern)
            external = None
            for node in caps.get("external", [])[:1]:
                for text, _ in _names(node, settings.get("external.part")):
                    external = normalise(text, self._spec.case_insensitive)
                    break
            nodes = caps.get("name", [])
            if not nodes:
                yield pattern, caps, "", 0, external
                continue
            for name, line in _names(nodes[0], settings.get("name.part")):
                yield pattern, caps, name, line, external

    def _extract(self, base: ParsedFile, module: Unit, source: bytes) -> ParsedFile:
        assert self._query is not None
        ci = self._spec.case_insensitive
        path = base.path
        tree = self._parser.parse(source)

        defs: list[_Def] = []
        headers: list[tuple[Node, str, str, str, int]] = []
        ends: list[tuple[Node, str]] = []  # @definition.<kind>.end
        refs: list[_Ref] = []
        marks: list[_Mark] = []
        sql_warnings: list[Diagnostic] = []  # statements sqlglot could not read
        arguments: dict[int, set[int]] = {}  # @arguments node -> argument nodes
        parameters: dict[int, dict[int, str]] = {}  # @parameters -> byte: type

        for pattern, caps, raw, line, external in self._matches(tree.root_node):
            names = caps.get("name", [])
            name_node = names[0] if names else None
            qual_nodes = caps.get("qualifier", [])
            qualifier = normalise(_text(qual_nodes[0]), ci) if qual_nodes else None
            owner_nodes = caps.get("owner", [])
            owner = normalise(_text(owner_nodes[0]), ci) if owner_nodes else None
            is_variable = bool(caps.get("variable"))
            arg_list = caps.get("arguments", [])
            args_id = arg_list[0].id if arg_list else None
            if args_id is not None:
                arguments.setdefault(args_id, set()).update(
                    n.id for n in caps.get("argument", [])
                )
            param_list = caps.get("parameters", [])
            params_id = param_list[0].id if param_list else None
            if params_id is not None:
                found = parameters.setdefault(params_id, {})
                for n in caps.get("parameter.type", []):
                    found[n.start_byte] = _parameter_type(n, ci)
            for cap, nodes in caps.items():
                if cap in _FACT_HELPERS:
                    continue
                if cap in _NAME_HELPERS:
                    continue
                if cap.startswith("_") or cap == "constant.value":
                    continue
                node = nodes[0]
                if cap == "binding.value":
                    continue
                if cap.startswith("definition.") and cap.endswith(".end"):
                    ends.append((node, cap.split(".")[1]))
                    continue
                if cap == "binding.target":
                    values = caps.get("binding.value", [])
                    refs.append(
                        _Ref(
                            node.start_byte,
                            "binding",
                            normalise(_text(node), ci),
                            node.start_point[0] + 1,
                            value=normalise(_text(values[0]), ci) if values else None,
                            initial=False,
                        )
                    )
                    continue
                if cap == "constant.name":
                    values = caps.get("constant.value", [])
                    refs.append(
                        _Ref(
                            node.start_byte,
                            "binding",
                            normalise(_text(node), ci),
                            node.start_point[0] + 1,
                            value=normalise(_text(values[0]), ci) if values else None,
                        )
                    )
                    continue
                if cap in ("store.break", "store.end"):
                    marks.append(_Mark(node.start_byte, cap.split(".")[1]))
                    continue
                if name_node is None:
                    continue
                target = normalise(raw, ci)
                if not target:
                    continue
                form: TargetForm = (
                    "literal"
                    if _is_literal(name_node)
                    else ("variable" if is_variable else "name")
                )
                parts = cap.split(".")
                if parts[0] == "store":
                    marks.append(_Mark(node.start_byte, parts[1], target))
                elif parts[0] == "definition" and len(parts) >= 2:
                    if parts[-1] == "header":
                        headers.append(
                            (node, parts[1], target, _spelling(raw), pattern)
                        )
                    else:
                        defs.append(
                            _Def(
                                params_id,
                                node.start_byte,
                                node.end_byte,
                                parts[1],
                                target,
                                _spelling(raw),
                                node.start_point[0] + 1,
                                node.end_point[0] + 1,
                                owner=owner,
                                external=external,
                            )
                        )
                elif parts[:2] == ["reference", "call"]:
                    scope = _CALL_SCOPES.get(parts[2] if len(parts) > 2 else "any")
                    refs.append(
                        _Ref(
                            name_node.start_byte,
                            "call",
                            target,
                            line,
                            form=form,
                            scope=scope or "any",
                            qualifier=qualifier,
                            args_id=args_id,
                            names_event=bool(caps.get("names_event")),
                        )
                    )
                elif parts[:2] == ["reference", "include"]:
                    refs.append(
                        _Ref(name_node.start_byte, "include", target, line, form=form)
                    )
                elif parts[:2] == ["reference", "inherit"]:
                    refs.append(_Ref(name_node.start_byte, "inherit", target, line))
                elif parts[:3] == ["reference", "data", "sql"]:
                    op = parts[3] if len(parts) > 3 else "read"
                    sql_found = sql_tables(raw, op)
                    if sql_found.error:
                        sql_warnings.append(
                            Diagnostic(
                                path,
                                line,
                                f"SQL not read: {sql_found.error}",
                                "warning",
                            )
                        )
                    for table, table_op, offset in sql_found.tables:
                        schema, _, table_name = table.rpartition(".")
                        refs.append(
                            _Ref(
                                name_node.start_byte,
                                "data",
                                normalise(table_name, ci),
                                line + offset,
                                qualifier=normalise(schema, ci) if schema else None,
                                store_kind="table",
                                op=_DATA_OPS[table_op],
                            )
                        )
                elif parts[:2] == ["reference", "data"]:
                    refs.append(
                        _Ref(
                            name_node.start_byte,
                            "data",
                            target,
                            line,
                            form=form,
                            qualifier=qualifier,
                            store_kind=parts[2] if len(parts) > 2 else "unknown",
                            op=_DATA_OPS.get(parts[3] if len(parts) > 3 else "access")
                            or "access",
                            lookup=parts[4] if len(parts) > 4 else "",
                            external=external,
                        )
                    )

        defs.extend(_header_extents(headers, ends))
        units, spans, warnings = _nest(defs, module, path, parameters)
        return replace(
            base,
            entities=_with_bases(units, spans, refs, module),
            calls=_calls(refs, spans, module, arguments),
            includes=_includes(refs, spans, module),
            data_accesses=_data_accesses(refs, spans, module, marks),
            bindings=_bindings(refs, spans, module),
            diagnostics=_syntax_diagnostics(tree.root_node, path)
            + tuple(warnings)
            + tuple(sql_warnings),
        )


def _blank_leading(source: str, pattern: re.Pattern[str] | None) -> str:
    """Blank the leading lines that match *pattern* (language.toml
    `blank_leading_lines`). Each line becomes spaces of the same UTF-8 length,
    so line numbers and byte offsets stay those of the original file."""
    if pattern is None:
        return source
    lines = source.splitlines(keepends=True)
    for i, line in enumerate(lines):
        body = line.rstrip("\r\n")
        if not pattern.match(body):
            break
        lines[i] = " " * len(body.encode("utf-8")) + line[len(body) :]
    return "".join(lines)


#: Captures that belong to a @definition or a @reference in the same pattern.
_NAME_HELPERS = frozenset(
    {"name", "qualifier", "owner", "variable", "module.name", "external"}
)
#: Captures that only feed argument counts and parameter types.
_FACT_HELPERS = frozenset(
    {"arguments", "argument", "parameters", "parameter.type", "names_event"}
)


def _parameter_type(type_node: Node, case_insensitive: bool) -> str:
    """A parameter's declared type, normalised; `[]` when it is an array.

    The array mark comes from the parameter that holds the type, so `long al[]`
    and `long al` are different signatures, as they are to the compiler.
    """
    text = " ".join(_text(type_node).split())
    if case_insensitive:
        text = text.lower()
    holder = type_node.parent
    if holder is not None and "[" in _text(holder)[len(_text(type_node)) :]:
        text += "[]"
    return text


def _params_of(
    d: _Def, parameters: dict[int, dict[int, str]]
) -> tuple[str, ...] | None:
    if d.params_id is None or d.params_id not in parameters:
        return None
    found = parameters[d.params_id]
    return tuple(found[b] for b in sorted(found))


# ---------------------------------------------------------------------------
# Units and scopes
# ---------------------------------------------------------------------------


def _header_extents(
    headers: list[tuple[Node, str, str, str, int]],
    ends: list[tuple[Node, str]] = (),  # type: ignore[assignment]
) -> list[_Def]:
    """Give header-only definitions an extent: from the header to just before
    the next sibling header of the same or an outer kind. Outer kinds are the
    ones whose pattern comes first in the .scm file. An end statement of the
    header's own kind closes it and belongs to it; one of an outer kind closes
    it just before."""
    if not headers:
        return []
    rank: dict[str, int] = {}
    for _n, kind, _name, _sp, pattern in headers:
        rank[kind] = min(rank.get(kind, pattern), pattern)
    by_parent: dict[int, list[tuple[Node, str, str, str, int]]] = {}
    for h in headers:
        parent = h[0].parent
        by_parent.setdefault(parent.id if parent else -1, []).append(h)

    out: list[_Def] = []
    for group in by_parent.values():
        parent = group[0][0].parent
        siblings = list(parent.children) if parent else [group[0][0]]
        index = {c.id: i for i, c in enumerate(siblings)}
        group.sort(key=lambda h: h[0].start_byte)
        for gi, (node, kind, name, spelling, _p) in enumerate(group):
            last = siblings[-1]
            for nxt, nkind, _, _sp, _p2 in group[gi + 1 :]:
                if rank[nkind] <= rank[kind]:
                    last = siblings[index[nxt.id] - 1]
                    break
            for end, ekind in sorted(ends, key=lambda e: e[0].start_byte):
                if ekind not in rank or rank[ekind] > rank[kind]:
                    continue
                if end.id not in index:
                    continue
                if not node.start_byte < end.start_byte <= last.start_byte:
                    continue
                last = end if ekind == kind else siblings[index[end.id] - 1]
                break
            out.append(
                _Def(
                    None,
                    node.start_byte,
                    last.end_byte,
                    kind,
                    name,
                    spelling,
                    node.start_point[0] + 1,
                    last.end_point[0] + 1,
                    header=True,
                )
            )
    return out


_SpanIndex = list[tuple[int, int, str]]  # (start_byte, end_byte, qualified_name)


def _nest(
    defs: list[_Def],
    module: Unit,
    path: str,
    parameters: dict[int, dict[int, str]] | None = None,
) -> tuple[list[Unit], _SpanIndex, list[Diagnostic]]:
    """Units in source order, each nested in the innermost unit containing it.

    A unit with an @owner is nested in the header unit of that name instead.
    When the file declares none (or several, none of them around it), it gets
    no owner, a qualified name `<owner>.<name>` at module level, and a
    warning: the owner is not guessed.

    A name defined twice in one parent gets `#2`, `#3` (ARCHITECTURE.md 4)."""
    seen: set[tuple[int, int, str]] = set()
    # of two patterns for one unit, the one that knows its outside name counts
    defs.sort(key=lambda d: (d.start, -d.end, d.external is None))
    stack: list[tuple[int, str]] = []
    placed: list[tuple[int, int, Unit]] = []
    spans: _SpanIndex = []
    taken: set[str] = {module.qualified_name}
    headers: dict[str, list[tuple[int, int, str]]] = {}
    owned: list[_Def] = []
    warnings: list[Diagnostic] = []

    def add(d: _Def, parent: str | None, qname: str) -> str:
        unique, n = qname, 1
        while unique in taken:
            n += 1
            unique = f"{qname}#{n}"
        taken.add(unique)
        unit = Unit(
            kind=d.kind,
            name=d.name,
            qualified_name=unique,
            span=Span(path, d.start_line, d.end_line),
            parent=parent or module.qualified_name,
            spelling=d.spelling if d.spelling != d.name else None,
            parameters=_params_of(d, parameters or {}),
            external=d.external,
        )
        placed.append((d.start, -d.end, unit))
        spans.append((d.start, d.end, unique))
        return unique

    for d in defs:
        if (d.start, d.end, d.name) in seen:
            continue
        seen.add((d.start, d.end, d.name))
        if d.owner:
            owned.append(d)
            continue
        while stack and stack[-1][0] <= d.start:
            stack.pop()
        parent = stack[-1][1] if stack else None
        unique = add(d, parent, f"{parent}.{d.name}" if parent else d.name)
        stack.append((d.end, unique))
        if d.header:
            headers.setdefault(d.name, []).append((d.start, d.end, unique))

    for d in owned:
        found = headers.get(d.owner or "", [])
        if len(found) > 1:  # several of that name: only the one around it
            found = [h for h in found if h[0] <= d.start < h[1]]
        if len(found) == 1:
            add(d, found[0][2], f"{found[0][2]}.{d.name}")
            continue
        add(d, None, f"{d.owner}.{d.name}")
        warnings.append(
            Diagnostic(
                path,
                d.start_line,
                f"{d.owner}.{d.name}: {d.owner} is not declared in this file "
                f"(an inherited item?), so its owner is not known",
                "warning",
            )
        )
    placed.sort(key=lambda p: (p[0], p[1]))
    return [module, *(u for _s, _e, u in placed)], spans, warnings


def _enclosing(byte: int, spans: _SpanIndex, module: Unit) -> str:
    best: tuple[int, str] | None = None
    for s, e, q in spans:
        if s <= byte < e and (best is None or e - s < best[0]):
            best = (e - s, q)
    return best[1] if best else module.qualified_name


def _with_bases(
    units: list[Unit], spans: _SpanIndex, refs: list[_Ref], module: Unit
) -> tuple[Unit, ...]:
    bases: dict[str, list[str]] = {}
    for r in refs:
        if r.kind == "inherit":
            owner = bases.setdefault(_enclosing(r.byte, spans, module), [])
            if r.target not in owner:
                owner.append(r.target)
    return tuple(
        replace(u, bases=tuple(bases[u.qualified_name]))
        if u.qualified_name in bases
        else u
        for u in units
    )


def _calls(
    refs: list[_Ref],
    spans: _SpanIndex,
    module: Unit,
    arguments: dict[int, set[int]] | None = None,
) -> tuple[CallSite, ...]:
    counts = arguments or {}
    out: dict[tuple[Any, ...], CallSite] = {}
    for r in refs:
        if r.kind != "call":
            continue
        c = CallSite(
            caller=_enclosing(r.byte, spans, module),
            callee_text=r.target,
            line=r.line,
            scope=r.scope,
            form=r.form,
            qualifier=r.qualifier,
            arg_count=len(counts[r.args_id]) if r.args_id in counts else None,
            names_event=r.names_event,
        )
        key = (c.caller, c.callee_text, c.line, c.scope, c.qualifier, c.arg_count)
        # one call can match a pattern with and without its optional marker
        if key not in out or c.names_event:
            out[key] = c
    return tuple(sorted(out.values(), key=lambda c: (c.line, c.callee_text)))


def _includes(refs: list[_Ref], spans: _SpanIndex, module: Unit) -> tuple[Include, ...]:
    out: dict[tuple[Any, ...], Include] = {}
    for r in refs:
        if r.kind == "include":
            i = Include(_enclosing(r.byte, spans, module), r.target, r.line, r.form)
            out.setdefault((i.scope, i.target, i.line), i)
    return tuple(sorted(out.values(), key=lambda i: (i.line, i.target)))


class _Declared:
    """The stores and records a file declares, by the program they are in."""

    def __init__(self, marks: list[_Mark], spans: _SpanIndex, module: Unit) -> None:
        self._spans, self._module = spans, module
        self._ends = sorted(m.byte for m in marks if m.kind == "end")
        #: (part of the file between two ends, unit, name) -> its stores
        self._stores: dict[tuple[int, str, str], set[str]] = {}
        current = ""  # "": not certain
        for m in sorted(marks, key=lambda m: m.byte):
            if m.kind in ("header", "break", "end"):
                current = m.name
            if m.name:
                key = (self._part(m.byte), _enclosing(m.byte, spans, module), m.name)
                self._stores.setdefault(key, set()).add(current)

    def _part(self, byte: int) -> int:
        return bisect(self._ends, byte)

    def find(self, r: _Ref) -> tuple[str | None, str]:
        """(store, the unit that declares it). None: not certain."""
        part, module = self._part(r.byte), self._module.qualified_name
        around = sorted((e - s, q) for s, e, q in self._spans if s <= r.byte < e)
        for unit in (*(q for _size, q in around), module):
            if found := self._stores.get((part, unit, r.target)):
                return (min(found) or None) if len(found) == 1 else None, unit
        return None, module


def _data_accesses(
    refs: list[_Ref], spans: _SpanIndex, module: Unit, marks: list[_Mark]
) -> tuple[DataAccess, ...]:
    declared = _Declared(marks, spans, module)
    # A qualified match (SCHEMA.TABLE) also fires the unqualified pattern on
    # SCHEMA; drop that shadow match.
    shadows = {(r.line, r.qualifier) for r in refs if r.kind == "data" and r.qualifier}
    out: dict[tuple[Any, ...], DataAccess] = {}
    for r in refs:
        if r.kind != "data":
            continue
        if r.qualifier is None and (r.line, r.target) in shadows:
            continue
        name, qualifier, form, record = r.target, r.qualifier, r.form, None
        if r.lookup:
            store, unit = declared.find(r)
            if store is None:
                form, record = "dynamic", r.target
            else:
                name, qualifier = store, unit
                record = r.target if r.lookup == "record" else None
        a = DataAccess(
            scope=_enclosing(r.byte, spans, module),
            store=DataStore(r.store_kind, name, qualifier),
            op=r.op,
            line=r.line,
            form=form,
            record=record,
            external=r.external,
        )
        out.setdefault((a.scope, a.store, a.op, a.line), a)
    return tuple(
        sorted(out.values(), key=lambda a: (a.line, a.store.kind, a.store.name, a.op))
    )


def _bindings(
    refs: list[_Ref], spans: _SpanIndex, module: Unit
) -> tuple[ValueBinding, ...]:
    out: dict[tuple[Any, ...], ValueBinding] = {}
    for r in refs:
        if r.kind == "binding":
            b = ValueBinding(
                _enclosing(r.byte, spans, module), r.target, r.value, r.line, r.initial
            )
            out.setdefault((b.scope, b.name, b.line, b.value, b.initial), b)
    return tuple(sorted(out.values(), key=lambda b: (b.line, b.name)))


def _syntax_diagnostics(root: Node, path: str) -> tuple[Diagnostic, ...]:
    """One error per outermost ERROR or MISSING node, so the file is partial."""
    if not root.has_error:
        return ()
    found: list[Diagnostic] = []
    stack = [root]
    while stack:
        n = stack.pop()
        if n.is_missing:
            found.append(Diagnostic(path, n.start_point[0] + 1, f"missing {n.type}"))
            continue
        if n.is_error:
            first, last = n.start_point[0] + 1, n.end_point[0] + 1
            where = f"line {first}" if first == last else f"lines {first}-{last}"
            found.append(Diagnostic(path, first, f"syntax error ({where})"))
            continue
        if n.has_error:
            stack.extend(n.children)
    found.sort(key=lambda d: (d.line or 0, d.message))
    if len(found) > MAX_ERROR_DIAGNOSTICS:
        rest = len(found) - MAX_ERROR_DIAGNOSTICS
        found = found[:MAX_ERROR_DIAGNOSTICS] + [
            Diagnostic(path, None, f"{rest} more syntax errors")
        ]
    return tuple(found)
