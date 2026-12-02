"""Python parser behaviour: entities, imports, calls, failures."""

from __future__ import annotations

import warnings

from legacy_alchemy.parsers.base import DYNAMIC_CALLEE, Entity, ParsedFile
from legacy_alchemy.parsers.languages.python import (
    PythonParser,
    module_qualified_name,
)


def parse(source: str, path: str = "m.py") -> ParsedFile:
    return PythonParser().parse_file(path, source)


def entity(parsed: ParsedFile, qname: str) -> Entity:
    matches = [e for e in parsed.entities if e.qualified_name == qname]
    assert len(matches) == 1, (qname, [e.qualified_name for e in parsed.entities])
    return matches[0]


def callees(parsed: ParsedFile, caller: str) -> list[str]:
    return [c.callee_text for c in parsed.calls if c.caller == caller]


# --- module names -------------------------------------------------------------


def test_module_qualified_names() -> None:
    assert module_qualified_name("m.py") == "m"
    assert module_qualified_name("pkg/mod.py") == "pkg.mod"
    assert module_qualified_name("pkg/__init__.py") == "pkg"
    assert module_qualified_name("a/b/__init__.py") == "a.b"
    assert module_qualified_name("__init__.py") == "__init__"


# --- entities -----------------------------------------------------------------


def test_kinds_and_qualified_names() -> None:
    p = parse(
        "def top():\n"
        "    def inner():\n"
        "        pass\n"
        "class C:\n"
        "    def method(self):\n"
        "        def nested():\n"
        "            pass\n"
        "    class Inner:\n"
        "        def deep(self): ...\n"
    )
    kinds = {e.qualified_name: e.kind for e in p.entities}
    assert kinds == {
        "m": "module",
        "m.top": "function",
        "m.top.inner": "function",
        "m.C": "class",
        "m.C.method": "method",
        "m.C.method.nested": "function",  # inside a method, but not a method itself
        "m.C.Inner": "class",
        "m.C.Inner.deep": "method",
    }
    assert entity(p, "m.C.method").parent == "m.C"
    assert entity(p, "m").parent is None


def test_entities_are_in_source_order_with_module_first() -> None:
    p = parse("def a(): ...\nclass B:\n    def c(self): ...\ndef d(): ...\n")
    assert [e.qualified_name for e in p.entities] == ["m", "m.a", "m.B", "m.B.c", "m.d"]


def test_async_function_and_signature() -> None:
    p = parse("async def go(a, b=1, *args, c: int = 2, **kw) -> None:\n    pass\n")
    sig = entity(p, "m.go").signature
    assert sig == "async def go(a, b=1, *args, c: int=2, **kw) -> None"


def test_class_signature_and_bases() -> None:
    p = parse(
        "class S(Base, mixins.M, metaclass=Meta):\n    pass\n\nclass Plain:\n    pass\n"
    )
    assert entity(p, "m.S").bases == ("Base", "mixins.M")
    assert entity(p, "m.S").signature == "class S(Base, mixins.M, metaclass=Meta)"
    assert entity(p, "m.Plain").signature == "class Plain"
    assert entity(p, "m.Plain").bases == ()


def test_span_starts_at_first_decorator() -> None:
    p = parse("x = 1\n\n@dec\n@other(1)\ndef f():\n    return 1\n")
    f = entity(p, "m.f")
    assert (f.span.start_line, f.span.end_line) == (3, 6)
    assert f.decorators == ("dec", "other(1)")


def test_spans_cover_whole_body() -> None:
    p = parse(
        "class C:\n    def a(self):\n        x = 1\n        return x\n\n    b = 2\n"
    )
    assert (entity(p, "m.C").span.start_line, entity(p, "m.C").span.end_line) == (1, 6)
    assert (entity(p, "m.C.a").span.start_line, entity(p, "m.C.a").span.end_line) == (
        2,
        4,
    )
    assert (entity(p, "m").span.start_line, entity(p, "m").span.end_line) == (1, 7)


def test_docstrings() -> None:
    p = parse(
        '"""Mod doc."""\n\nclass C:\n    """Class doc."""\n\n'
        'def f():\n    """Fn\n    doc."""\n'
    )
    assert entity(p, "m").docstring == "Mod doc."
    assert entity(p, "m.C").docstring == "Class doc."
    assert entity(p, "m.f").docstring == "Fn\ndoc."


def test_no_docstring_is_none() -> None:
    assert entity(parse("def f(): ...\n"), "m.f").docstring is None


# --- imports ------------------------------------------------------------------


def test_import_forms() -> None:
    p = parse(
        "import os, sys as system\n"
        "import a.b.c\n"
        "from x.y import p, q as r\n"
        "from . import z\n"
        "from ..up import w\n"
        "from m import *\n"
    )
    got = [(i.target, i.names, i.aliases, i.level) for i in p.imports]
    assert got == [
        ("os", (), (), 0),
        ("sys", (), (("sys", "system"),), 0),
        ("a.b.c", (), (), 0),
        ("x.y", ("p", "q"), (("q", "r"),), 0),
        ("", ("z",), (), 1),
        ("up", ("w",), (), 2),
        ("m", ("*",), (), 0),
    ]
    assert [i.line for i in p.imports] == [1, 1, 2, 3, 4, 5, 6]


def test_import_top_level_flag_and_scope() -> None:
    p = parse(
        "import a\n"
        "try:\n"
        "    import b\n"
        "except ImportError:\n"
        "    pass\n"
        "def f():\n"
        "    import c\n"
        "class K:\n"
        "    import d\n"
    )
    by_target = {i.target: (i.top_level, i.scope) for i in p.imports}
    assert by_target == {
        "a": (True, "m"),
        "b": (False, "m"),
        "c": (False, "m.f"),
        "d": (False, "m.K"),
    }


# --- calls --------------------------------------------------------------------


def test_call_text_forms() -> None:
    p = parse(
        "def f():\n"
        "    helper()\n"
        "    self.save()\n"
        "    utils.fmt.render(1)\n"
        "    handlers[0]()\n"
        "    make()()\n"
        "    (lambda: 1)()\n"
        "    a.b().c()\n"
    )
    assert callees(p, "m.f") == [
        "helper",
        "self.save",
        "utils.fmt.render",
        DYNAMIC_CALLEE,
        DYNAMIC_CALLEE,  # make()() outer call
        "make",  # make() inner call
        DYNAMIC_CALLEE,  # (lambda: 1)()
        DYNAMIC_CALLEE,  # a.b().c(): target is an attribute of a call result
        "a.b",
    ]


def test_super_call_is_kept_as_text() -> None:
    p = parse("class C(B):\n    def f(self):\n        super().f()\n")
    assert "super().f" in callees(p, "m.C.f")


def test_nested_call_arguments_are_both_recorded() -> None:
    p = parse("def f():\n    outer(inner(x))\n")
    assert callees(p, "m.f") == ["outer", "inner"]


def test_call_attribution_to_enclosing_scope() -> None:
    p = parse(
        "top()\n"
        "@deco(1)\n"
        "def f(a=default()):\n"
        "    body()\n"
        "class C(make_base()):\n"
        "    attr = in_class()\n"
        "    def m(self):\n"
        "        return [x() for x in items()]\n"
    )
    assert callees(p, "m") == ["top", "deco", "default", "make_base"]
    assert callees(p, "m.f") == ["body"]
    assert callees(p, "m.C") == ["in_class"]
    assert callees(p, "m.C.m") == ["x", "items"]


def test_call_lines() -> None:
    p = parse("def f():\n    a()\n\n    b()\n")
    assert [(c.callee_text, c.line) for c in p.calls] == [("a", 2), ("b", 4)]


# --- failure handling ---------------------------------------------------------


def test_syntax_error_becomes_diagnostic_with_module_entity_only() -> None:
    p = parse("import os\n\ndef broken(:\n    pass\n", path="pkg/bad.py")
    assert [e.qualified_name for e in p.entities] == ["pkg.bad"]
    assert p.imports == () and p.calls == ()
    assert len(p.diagnostics) == 1
    diag = p.diagnostics[0]
    assert diag.path == "pkg/bad.py" and diag.line == 3
    assert diag.message.startswith("SyntaxError")


def test_null_byte_becomes_diagnostic_not_exception() -> None:
    p = parse("x = 1\0\n")
    assert p.diagnostics and p.entities[0].kind == "module"


def test_empty_source() -> None:
    p = parse("")
    assert p.lines == 1
    assert [e.kind for e in p.entities] == ["module"]
    assert p.diagnostics == ()


def test_invalid_escape_does_not_emit_a_warning() -> None:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        parse('x = "\\d+"\ny = "\\q"\n')
    assert caught == []


def test_parse_is_independent_of_the_filesystem() -> None:
    p = parse("def f(): ...\n", path="does/not/exist/anywhere.py")
    assert entity(p, "does.not.exist.anywhere.f").kind == "function"


def test_parser_returns_empty_sha256_for_the_framework_to_fill() -> None:
    assert parse("x = 1\n").sha256 == ""
