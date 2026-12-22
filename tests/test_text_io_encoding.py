"""R1.2: every text file the tool reads or writes names its encoding.

Without an explicit encoding, Python uses the locale code page on Windows
(cp1252 and similar). That corrupts non-ASCII text and makes the output differ
between systems. Generated files also pass `newline="\\n"` so a Windows run
produces the same bytes as a Linux run.
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).parents[1] / "src"


def _has_kw(call: ast.Call, name: str) -> bool:
    return any(k.arg == name for k in call.keywords)


def _is_binary_mode(call: ast.Call, mode_pos: int) -> bool:
    mode: ast.expr | None = None
    if len(call.args) > mode_pos:
        mode = call.args[mode_pos]
    for k in call.keywords:
        if k.arg == "mode":
            mode = k.value
    return (
        isinstance(mode, ast.Constant)
        and isinstance(mode.value, str)
        and "b" in mode.value
    )


def text_io_violations(source: str) -> list[str]:
    """Describe each text read or write in *source* that lacks an encoding."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Attribute):
            if func.attr == "read_text":
                if not (_has_kw(node, "encoding") or len(node.args) >= 1):
                    found.append(f"line {node.lineno}: read_text without encoding")
            elif func.attr == "write_text":
                if not (_has_kw(node, "encoding") or len(node.args) >= 2):
                    found.append(f"line {node.lineno}: write_text without encoding")
                if not (_has_kw(node, "newline") or len(node.args) >= 4):
                    found.append(f"line {node.lineno}: write_text without newline")
            elif func.attr == "open" and not _is_binary_mode(node, 0):
                # Path.open(mode, buffering, encoding, ...); other .open() calls
                # (zip, sqlite, state objects) take no encoding, so only flag a
                # call that clearly looks like a text-mode Path.open.
                if node.args or node.keywords:
                    if any(k.arg in {"mode"} for k in node.keywords) or (
                        node.args
                        and isinstance(node.args[0], ast.Constant)
                        and isinstance(node.args[0].value, str)
                    ):
                        if not _has_kw(node, "encoding"):
                            found.append(f"line {node.lineno}: open without encoding")
        elif isinstance(func, ast.Name) and func.id == "open":
            if not _is_binary_mode(node, 1) and not _has_kw(node, "encoding"):
                found.append(f"line {node.lineno}: open without encoding")
    return found


def test_detector_flags_each_style() -> None:
    assert text_io_violations("p.read_text()") != []
    assert text_io_violations("p.read_text(encoding='utf-8')") == []
    assert text_io_violations("p.read_text('utf-8')") == []
    assert text_io_violations("p.write_text(s)") != []
    assert text_io_violations("p.write_text(s, encoding='utf-8')") != []
    assert (
        text_io_violations("p.write_text(s, encoding='utf-8', newline='\\n')") == []
    )
    assert text_io_violations("open(p)") != []
    assert text_io_violations("open(p, 'r')") != []
    assert text_io_violations("open(p, 'rb')") == []
    assert text_io_violations("open(p, encoding='utf-8')") == []
    assert text_io_violations("self.open(legacy_dir)") == []


def test_src_names_an_encoding_on_every_text_file_access() -> None:
    offenders: dict[str, list[str]] = {}
    for path in sorted(SRC.rglob("*.py")):
        hits = text_io_violations(path.read_text(encoding="utf-8"))
        if hits:
            offenders[path.relative_to(SRC).as_posix()] = hits
    assert offenders == {}
