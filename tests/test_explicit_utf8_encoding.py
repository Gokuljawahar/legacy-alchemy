"""Ensure all read_text/write_text calls in src/ pass an explicit UTF-8 encoding."""

import ast
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent.parent / "src"


def test_all_text_io_specifies_explicit_utf8_encoding() -> None:
    missing: list[str] = []
    for py_file in sorted(SRC_DIR.rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in ("read_text", "write_text")
            ):
                enc_kw = next(
                    (kw for kw in node.keywords if kw.arg == "encoding"), None
                )
                is_utf8 = (
                    enc_kw is not None
                    and isinstance(enc_kw.value, ast.Constant)
                    # utf-8-sig also accepts the byte order mark Windows editors add
                    and str(enc_kw.value.value).lower() in ("utf-8", "utf-8-sig")
                )
                if not is_utf8:
                    rel = py_file.relative_to(SRC_DIR)
                    missing.append(f"{rel}:{node.lineno} {node.func.attr}()")

    assert not missing, (
        "Found read_text/write_text calls without encoding='utf-8':\n"
        + "\n".join(missing)
    )
