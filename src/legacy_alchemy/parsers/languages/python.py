"""Python parser built on the standard-library `ast` module.

Entities: the module, classes, functions and methods, including nested ones.
A function directly inside a class body is a "method". Anything else, including
a function nested in a method, is a "function".

Spans start at the first decorator when there is one, so an excerpt shows the
whole definition, and end at `end_lineno`.

Conditional redefinitions (`if x: def f()  else: def f()`) produce two entities
with the same qualified name. The resolver decides what to do with them.
"""

from __future__ import annotations

import ast
import warnings

from legacy_alchemy.parsers.base import (
    DYNAMIC_CALLEE,
    CallSite,
    Diagnostic,
    Entity,
    EntityKind,
    ImportRef,
    ParsedFile,
    Span,
)
from legacy_alchemy.parsers.registry import register

_FunctionNode = ast.FunctionDef | ast.AsyncFunctionDef


def module_qualified_name(relative_path: str) -> str:
    """`pkg/mod.py` -> `pkg.mod`; `pkg/__init__.py` -> `pkg`."""
    parts = relative_path.removesuffix(".py").split("/")
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts) or "__init__"


def _callee_text(func: ast.expr) -> str:
    """Dotted source text of a call target, or DYNAMIC_CALLEE."""
    attrs: list[str] = []
    node = func
    while isinstance(node, ast.Attribute):
        attrs.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        return ".".join([node.id, *reversed(attrs)])
    # `super().method(...)` is common enough to keep as text.
    if (
        attrs
        and isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "super"
    ):
        return ".".join(["super()", *reversed(attrs)])
    return DYNAMIC_CALLEE


def _signature(node: ast.ClassDef | _FunctionNode) -> str:
    if isinstance(node, ast.ClassDef):
        parts = [ast.unparse(b) for b in node.bases]
        parts += [ast.unparse(k) for k in node.keywords]
        return (
            f"class {node.name}({', '.join(parts)})" if parts else f"class {node.name}"
        )
    prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    text = f"{prefix} {node.name}({ast.unparse(node.args)})"
    if node.returns is not None:
        text += f" -> {ast.unparse(node.returns)}"
    return text


class _Collector(ast.NodeVisitor):
    def __init__(self, relative_path: str, module_qname: str, tree: ast.Module) -> None:
        self.path = relative_path
        self.entities: list[Entity] = []
        self.imports: list[ImportRef] = []
        self.calls: list[CallSite] = []
        self._top_level = {id(n) for n in tree.body}
        # (qualified_name, kind) of the innermost enclosing entity
        self._scope: list[tuple[str, EntityKind]] = [(module_qname, "module")]

    # -- definitions --------------------------------------------------------

    def _define(self, node: ast.ClassDef | _FunctionNode, kind: EntityKind) -> str:
        parent, _ = self._scope[-1]
        qname = f"{parent}.{node.name}"
        start = min([d.lineno for d in node.decorator_list], default=node.lineno)
        self.entities.append(
            Entity(
                kind=kind,
                name=node.name,
                qualified_name=qname,
                span=Span(self.path, start, node.end_lineno or node.lineno),
                parent=parent,
                signature=_signature(node),
                docstring=ast.get_docstring(node),
                decorators=tuple(ast.unparse(d) for d in node.decorator_list),
                bases=tuple(ast.unparse(b) for b in node.bases)
                if isinstance(node, ast.ClassDef)
                else (),
            )
        )
        return qname

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        # Decorators, bases and keywords run in the enclosing scope.
        for d in node.decorator_list:
            self.visit(d)
        for b in node.bases:
            self.visit(b)
        for k in node.keywords:
            self.visit(k)
        qname = self._define(node, "class")
        self._scope.append((qname, "class"))
        for stmt in node.body:
            self.visit(stmt)
        self._scope.pop()

    def _visit_function(self, node: _FunctionNode) -> None:
        for d in node.decorator_list:
            self.visit(d)
        # Defaults and annotations are evaluated in the enclosing scope.
        self.visit(node.args)
        if node.returns is not None:
            self.visit(node.returns)
        kind: EntityKind = "method" if self._scope[-1][1] == "class" else "function"
        qname = self._define(node, kind)
        self._scope.append((qname, kind))
        for stmt in node.body:
            self.visit(stmt)
        self._scope.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_function(node)

    # -- imports ------------------------------------------------------------

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self.imports.append(
                ImportRef(
                    source=self.path,
                    target=alias.name,
                    names=(),
                    aliases=((alias.name, alias.asname),)
                    if alias.asname is not None
                    else (),
                    level=0,
                    line=node.lineno,
                    scope=self._scope[-1][0],
                    top_level=id(node) in self._top_level,
                )
            )

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        aliases = tuple((a.name, a.asname) for a in node.names if a.asname is not None)
        self.imports.append(
            ImportRef(
                source=self.path,
                target=node.module or "",
                names=tuple(a.name for a in node.names),
                aliases=aliases,
                level=node.level,
                line=node.lineno,
                scope=self._scope[-1][0],
                top_level=id(node) in self._top_level,
            )
        )

    # -- calls --------------------------------------------------------------

    def visit_Call(self, node: ast.Call) -> None:
        self.calls.append(
            CallSite(self._scope[-1][0], _callee_text(node.func), node.lineno)
        )
        self.generic_visit(node)


@register
class PythonParser:
    language = "python"
    extensions = (".py",)
    version = "1"

    def parse_file(self, relative_path: str, source: str) -> ParsedFile:
        lines = source.count("\n") + 1
        module_qname = module_qualified_name(relative_path)
        module = Entity(
            kind="module",
            name=module_qname.rsplit(".", 1)[-1],
            qualified_name=module_qname,
            span=Span(relative_path, 1, lines),
            parent=None,
        )
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")  # e.g. SyntaxWarning: invalid escape
                tree = ast.parse(source)
        except SyntaxError as exc:
            return self._failed(
                relative_path, lines, module, exc.lineno, f"SyntaxError: {exc.msg}"
            )
        except (ValueError, RecursionError) as exc:
            return self._failed(
                relative_path, lines, module, None, f"{type(exc).__name__}: {exc}"
            )

        collector = _Collector(relative_path, module_qname, tree)
        for stmt in tree.body:
            collector.visit(stmt)
        module = Entity(
            kind="module",
            name=module.name,
            qualified_name=module_qname,
            span=module.span,
            parent=None,
            docstring=ast.get_docstring(tree),
        )
        return ParsedFile(
            path=relative_path,
            language=self.language,
            lines=lines,
            entities=(module, *collector.entities),
            imports=tuple(collector.imports),
            calls=tuple(collector.calls),
        )

    def _failed(
        self,
        relative_path: str,
        lines: int,
        module: Entity,
        line: int | None,
        message: str,
    ) -> ParsedFile:
        return ParsedFile(
            path=relative_path,
            language=self.language,
            lines=lines,
            entities=(module,),
            diagnostics=(Diagnostic(relative_path, line, message),),
        )
