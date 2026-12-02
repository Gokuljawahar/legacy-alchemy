"""Structural fact extraction, driven by tree-sitter queries.

There is no language-specific parsing code here. For each language:

  * the grammar (see grammars.py) turns source into a syntax tree, and
  * a declarative query file (languages/queries/<lang>.scm) says which
    nodes are definitions, calls, includes and data accesses.

This module runs the query and normalises the captures into language-agnostic
facts. Capture-name conventions used by every query file:

  @module.name                     name the file declares itself as
                                   (COBOL PROGRAM-ID, PB object, PL/SQL package…)
  @definition.<kind>  + @name      a named unit of code: program, section,
                                   paragraph, procedure, function, subroutine,
                                   method, event, class, package, job, step…
  @reference.call.local  + @name   call that can only target this file
                                   (COBOL PERFORM, RPG EXSR)
  @reference.call.program + @name  call to another program/module by name
                                   (COBOL CALL / CICS LINK, XCTL; JCL EXEC PGM=)
  @reference.call  + @name         call to a routine: local first, then global
  @reference.include + @name       textual include (COPY, %INCLUDE, /COPY)
  @reference.inherit + @name       ancestor type (PowerBuilder `from w_sheet`)
  @reference.data.<kind>.<op> + @name
                                   access to a data store; kind = table | file |
                                   dataset | queue | screen, op = read | write |
                                   update | delete | access
  @reference.data.sql.<op> + @name SQL text whose tables are extracted by
                                   _sql_tables (FROM/JOIN read, INTO write…)

Everything else (which definition encloses a reference, nesting, name
normalisation) is computed from node byte ranges, not by inspecting text.

Exception: Python is parsed with the standard-library ``ast`` module, which
produces the ``imports`` / ``calls`` facts consumed by ``resolver``.
"""

from __future__ import annotations

import ast
import re
from dataclasses import asdict, dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

from tree_sitter import Node, Query, QueryCursor, QueryError

from legacy_alchemy import grammars

MODULE_SCOPE = "<module>"


@dataclass(frozen=True)
class SymbolDef:
    name: str
    qualname: str
    kind: str
    start_line: int  # 1-based, inclusive
    end_line: int  # 1-based, inclusive
    parent: str | None = None


@dataclass(frozen=True)
class Reference:
    kind: str  # call | include | data
    target: str  # normalised name
    line: int
    caller: str | None  # qualname of the enclosing definition, None = file level
    scope: str = "any"  # calls: local | program | any
    data_kind: str = ""  # data: table | file | dataset | queue | screen
    op: str = ""  # data: read | write | update | delete | access
    via: str = ""  # variable the target was resolved through, if any


@dataclass(frozen=True)
class ImportRef:
    """One imported name (Python). ``import a, b`` yields two ImportRefs."""

    module: str  # "a.b"; "" for ``from . import x``
    name: str | None = None  # None => ``import a.b``; "*" => star import
    alias: str | None = None
    level: int = 0  # leading dots of a relative import
    raw: str = ""  # source line as written
    line: int = 0


@dataclass(frozen=True)
class CallRef:
    """A call site whose callee is a plain dotted name (Python)."""

    target: str  # e.g. "func", "self.save", "models.User"
    caller: str  # enclosing qualname, or MODULE_SCOPE
    line: int


@dataclass
class ParsedFile:
    module_names: list[str] = field(default_factory=list)
    symbols: list[SymbolDef] = field(default_factory=list)
    references: list[Reference] = field(default_factory=list)
    imports: list[ImportRef] = field(default_factory=list)
    calls: list[CallRef] = field(default_factory=list)
    parsed: bool = False  # False => no grammar for this language
    error_nodes: int = 0
    error_lines: int = 0  # source lines covered by ERROR nodes
    error: str = ""  # fatal problem (grammar missing, query broken…)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> ParsedFile:
        return cls(
            module_names=list(d.get("module_names", [])),
            symbols=[SymbolDef(**s) for s in d.get("symbols", [])],
            references=[Reference(**r) for r in d.get("references", [])],
            imports=[ImportRef(**i) for i in d.get("imports", [])],
            calls=[CallRef(**c) for c in d.get("calls", [])],
            parsed=d.get("parsed", False),
            error_nodes=d.get("error_nodes", 0),
            error_lines=d.get("error_lines", 0),
            error=d.get("error", ""),
        )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_QUOTES = "'\"`"


def normalise(text: str, case_insensitive: bool) -> str:
    s = text.strip().strip(_QUOTES).strip().rstrip(".").strip()
    return s.upper() if case_insensitive else s


def _text(node: Node) -> str:
    return (node.text or b"").decode("utf-8", errors="replace")


_SQL_STRING = re.compile(r"'(?:[^']|'')*'")
_SQL_NAME = r'"?[A-Za-z_#@$][\w#@$]*"?(?:\s*\.\s*"?[A-Za-z_#@$][\w#@$]*"?)?'
_SQL_TABLE = re.compile(
    r"\b(FROM|JOIN|INTO|UPDATE)\s+("
    + _SQL_NAME
    + r"(?:\s*(?:\w+\s*)?,\s*"
    + _SQL_NAME
    + r")*)",
    re.I,
)
_SQL_LIST_ITEM = re.compile(_SQL_NAME)
_SQL_NOT_TABLES = {"SELECT", "DUAL", "WHERE", "SET", "VALUES"}


def _sql_tables(sql: str, statement_op: str) -> list[tuple[str, str, int]]:
    """Tables named in SQL text: (table, op, line offset within *sql*).

    Deterministic and approximate: FROM/JOIN -> read (delete in a DELETE),
    INTO -> write (skipped for SELECT … INTO :host-variables), UPDATE -> update.
    Comma lists after FROM are split; aliases are dropped."""
    text = _SQL_STRING.sub(lambda m: " " * len(m.group(0)), sql)  # keep offsets
    out: list[tuple[str, str, int]] = []
    for m in _SQL_TABLE.finditer(text):
        kw = m.group(1).upper()
        if kw == "INTO" and statement_op == "read":
            continue  # SELECT … INTO :var is host variables
        op = {"FROM": "read", "JOIN": "read", "INTO": "write", "UPDATE": "update"}[kw]
        if kw == "FROM" and statement_op == "delete":
            op = "delete"
        items = [m.group(2)] if kw != "FROM" else m.group(2).split(",")
        line = text.count("\n", 0, m.start(2))
        for item in items:
            first = _SQL_LIST_ITEM.search(item)
            if not first:
                continue
            name = re.sub(r'\s|"', "", first.group(0))
            if name.upper() not in _SQL_NOT_TABLES:
                out.append((name, op, line))
    return out


@cache
def _query(language_id: str) -> Query | None:
    spec = grammars.catalog().languages[language_id]
    if not spec.query or not spec.grammar:
        return None
    path = grammars.QUERIES_DIR / spec.query
    return Query(grammars.load_language(spec.grammar), path.read_text(encoding="utf-8"))


def _count_errors(root: Node) -> tuple[int, int]:
    """(ERROR/MISSING node count, distinct source lines inside ERROR nodes)."""
    if not root.has_error:
        return 0, 0
    nodes = 0
    lines: set[int] = set()
    stack = [root]
    while stack:
        n = stack.pop()
        if n.is_error or n.is_missing:
            nodes += 1
            lines.update(range(n.start_point[0], n.end_point[0] + 1))
            continue
        if n.has_error:
            stack.extend(n.children)
    return nodes, len(lines)


# ---------------------------------------------------------------------------
# Extraction
# ---------------------------------------------------------------------------


def _dotted(node: ast.expr) -> str | None:
    """``a.b.c`` for Name/Attribute chains, None for anything else."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _dotted(node.value)
        return f"{base}.{node.attr}" if base else None
    return None


def _parse_python(source: str) -> ParsedFile:
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return ParsedFile(error=f"SyntaxError: {exc}")

    out = ParsedFile(parsed=True)
    lines = source.splitlines()

    def raw(node: ast.stmt) -> str:
        return lines[node.lineno - 1].strip() if 0 < node.lineno <= len(lines) else ""

    def visit(node: ast.AST, scope: str | None) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            kind = "class" if isinstance(node, ast.ClassDef) else "function"
            qual = f"{scope}.{node.name}" if scope else node.name
            out.symbols.append(
                SymbolDef(
                    node.name,
                    qual,
                    kind,
                    node.lineno,
                    node.end_lineno or node.lineno,
                    scope,
                )
            )
            # decorators and base classes are evaluated in the enclosing scope
            outer = [
                *node.decorator_list,
                *(node.bases if isinstance(node, ast.ClassDef) else []),
            ]
            for expr in outer:
                visit(expr, scope)
            for stmt in node.body:
                visit(stmt, qual)
            return
        if isinstance(node, ast.Import):
            for a in node.names:
                out.imports.append(
                    ImportRef(a.name, None, a.asname, 0, raw(node), node.lineno)
                )
            return
        if isinstance(node, ast.ImportFrom):
            for a in node.names:
                out.imports.append(
                    ImportRef(
                        node.module or "",
                        a.name,
                        a.asname,
                        node.level or 0,
                        raw(node),
                        node.lineno,
                    )
                )
            return
        if isinstance(node, ast.Call):
            target = _dotted(node.func)
            if target:
                out.calls.append(CallRef(target, scope or MODULE_SCOPE, node.lineno))
        for child in ast.iter_child_nodes(node):
            visit(child, scope)

    visit(tree, None)
    return out


def parse(language_id: str, source: str | bytes) -> ParsedFile:
    if language_id == "python":
        if isinstance(source, bytes):
            source = source.decode("utf-8", "replace")
        return _parse_python(source)
    if isinstance(source, str):
        source = source.encode("utf-8")

    spec = grammars.catalog().languages.get(language_id)
    if spec is None or not spec.grammar:
        return ParsedFile()
    try:
        parser = grammars.parser_for(spec.grammar)
        query = _query(language_id)
    except grammars.GrammarError as exc:
        return ParsedFile(error=str(exc))
    except FileNotFoundError:
        return ParsedFile(
            error=f"Query file {spec.query!r} for {language_id!r} is missing."
        )
    except QueryError as exc:
        return ParsedFile(error=f"Query file {spec.query!r} is invalid: {exc}")

    tree = parser.parse(source)
    out = ParsedFile(parsed=True)
    out.error_nodes, out.error_lines = _count_errors(tree.root_node)
    if query is None:
        return out

    ci = spec.case_insensitive
    # (start_byte, end_byte, kind, name, start_line, end_line)
    defs: list[tuple[int, int, str, str, int, int]] = []
    headers: list[tuple[Node, str, str, int]] = []  # (node, kind, name, pattern)
    refs: list[tuple[int, str, dict[str, Any]]] = []  # (byte, kind, attrs)
    constant_values: dict[str, set[str]] = {}

    for pattern, caps in QueryCursor(query).matches(tree.root_node):
        names = caps.get("name", [])
        name_node = names[0] if names else None
        qual = caps.get("qualifier", [])
        for cap, nodes in caps.items():
            if cap in ("name", "qualifier") or cap.startswith("_"):
                continue
            node = nodes[0]
            if cap == "module.name":
                n = normalise(_text(node), ci)
                if n and n not in out.module_names:
                    out.module_names.append(n)
                continue
            if cap == "constant.name":
                values = caps.get("constant.value", [])
                if values:
                    constant_values.setdefault(normalise(_text(node), ci), set()).add(
                        normalise(_text(values[0]), ci)
                    )
                continue
            if cap == "constant.value" or name_node is None:
                continue
            target = normalise(_text(name_node), ci)
            if qual:
                target = f"{normalise(_text(qual[0]), ci)}.{target}"
            if not target:
                continue
            parts = cap.split(".")
            if parts[0] == "definition" and len(parts) >= 2:
                if parts[-1] == "header":
                    headers.append((node, parts[1], target, pattern))
                else:
                    defs.append(
                        (
                            node.start_byte,
                            node.end_byte,
                            parts[1],
                            target,
                            node.start_point[0] + 1,
                            node.end_point[0] + 1,
                        )
                    )
            elif parts[:2] == ["reference", "call"]:
                scope = parts[2] if len(parts) > 2 else "any"
                refs.append(
                    (
                        name_node.start_byte,
                        "call",
                        {
                            "target": target,
                            "line": name_node.start_point[0] + 1,
                            "scope": scope,
                        },
                    )
                )
            elif parts[:2] == ["reference", "include"]:
                refs.append(
                    (
                        name_node.start_byte,
                        "include",
                        {"target": target, "line": name_node.start_point[0] + 1},
                    )
                )
            elif parts[:2] == ["reference", "inherit"]:
                refs.append(
                    (
                        name_node.start_byte,
                        "inherit",
                        {"target": target, "line": name_node.start_point[0] + 1},
                    )
                )
            elif parts[:3] == ["reference", "data", "sql"]:
                op = parts[3] if len(parts) > 3 else "read"
                for table, table_op, offset in _sql_tables(_text(name_node), op):
                    refs.append(
                        (
                            name_node.start_byte,
                            "data",
                            {
                                "target": normalise(table, ci),
                                "line": name_node.start_point[0] + 1 + offset,
                                "data_kind": "table",
                                "op": table_op,
                            },
                        )
                    )
            elif parts[:2] == ["reference", "data"]:
                refs.append(
                    (
                        name_node.start_byte,
                        "data",
                        {
                            "target": target,
                            "line": name_node.start_point[0] + 1,
                            "data_kind": parts[2] if len(parts) > 2 else "unknown",
                            "op": parts[3] if len(parts) > 3 else "access",
                        },
                    )
                )

    defs.extend(_header_extents(headers))

    # ---- definitions: de-duplicate, nest by byte range ----------------
    seen: set[tuple[int, int, str]] = set()
    defs.sort(key=lambda d: (d[0], -d[1]))
    stack: list[tuple[int, str]] = []  # (end_byte, qualname)
    spans: list[tuple[int, int, str]] = []
    for start, end, kind, name, start_line, end_line in defs:
        if (start, end, name) in seen:
            continue
        seen.add((start, end, name))
        while stack and stack[-1][0] <= start:
            stack.pop()
        parent = stack[-1][1] if stack else None
        qualname = f"{parent}.{name}" if parent else name
        out.symbols.append(
            SymbolDef(name, qualname, kind, start_line, end_line, parent)
        )
        stack.append((end, qualname))
        spans.append((start, end, qualname))

    # ---- constants: only unambiguous single-valued names --------------
    constants = {k: next(iter(v)) for k, v in constant_values.items() if len(v) == 1}

    # ---- references: attribute to innermost enclosing definition -----
    def enclosing(byte: int) -> str | None:
        best: tuple[int, str] | None = None
        for s, e, q in spans:
            if s <= byte < e and (best is None or e - s < best[0]):
                best = (e - s, q)
        return best[1] if best else None

    # A qualified match (SCHEMA.TABLE) also fires the unqualified pattern on
    # SCHEMA; drop that shadow match.
    qualified = {
        (a["line"], a["target"].split(".")[0])
        for _b, k, a in refs
        if k == "data" and "." in a["target"]
    }

    unique: set[tuple[Any, ...]] = set()
    for byte, kind, attrs in refs:
        if kind == "data" and (attrs["line"], attrs["target"]) in qualified:
            continue
        # Literal-valued variables: CALL WS-PGM / DATASET(WS-FILE) -> the literal
        if (kind == "data" or attrs.get("scope") == "program") and attrs[
            "target"
        ] in constants:
            attrs = {
                **attrs,
                "via": attrs["target"],
                "target": constants[attrs["target"]],
            }
        ref = Reference(kind=kind, caller=enclosing(byte), **attrs)
        key = (ref.kind, ref.target, ref.line, ref.scope, ref.data_kind, ref.op)
        if key not in unique:
            unique.add(key)
            out.references.append(ref)
    return out


def _header_extents(
    headers: list[tuple[Node, str, str, int]],
) -> list[tuple[int, int, str, str, int, int]]:
    """Give header-only definitions (COBOL paragraphs, JCL steps, asm labels…)
    an extent: from the header to just before the next sibling header of the
    same or an outer kind. Outer kinds are the ones whose pattern comes first
    in the .scm file (e.g. section before paragraph)."""
    if not headers:
        return []
    rank: dict[str, int] = {}
    for _n, kind, _name, pattern in headers:
        rank[kind] = min(rank.get(kind, pattern), pattern)
    by_parent: dict[int, list[tuple[Node, str, str, int]]] = {}
    for h in headers:
        parent = h[0].parent
        by_parent.setdefault(parent.id if parent else -1, []).append(h)

    out = []
    for group in by_parent.values():
        parent = group[0][0].parent
        siblings = list(parent.children) if parent else [group[0][0]]
        index = {c.id: i for i, c in enumerate(siblings)}
        group.sort(key=lambda h: h[0].start_byte)
        for gi, (node, kind, name, _p) in enumerate(group):
            last = siblings[-1]
            for nxt, nkind, _, _p2 in group[gi + 1 :]:
                if rank[nkind] <= rank[kind]:
                    last = siblings[index[nxt.id] - 1]
                    break
            out.append(
                (
                    node.start_byte,
                    last.end_byte,
                    kind,
                    name,
                    node.start_point[0] + 1,
                    last.end_point[0] + 1,
                )
            )
    return out


def parse_file(language_id: str, path: Path) -> ParsedFile:
    return parse(language_id, path.read_bytes())
