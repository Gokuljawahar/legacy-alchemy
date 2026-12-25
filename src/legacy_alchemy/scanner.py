"""Reading source files: `.legacyignore`, decoding, and file kinds that are
not a plug-in language.

Walking and parsing live in `parsers/project.py`; this module holds the
helpers they and the source readers share.

- `.legacyignore` uses pathspec gitignore semantics.
- `decode_source` handles UTF-8 and UTF-16 byte order marks (PowerBuilder
  exports), then UTF-8, then Windows-1252.
"""

from __future__ import annotations

import codecs
from pathlib import Path
from typing import Any

import pathspec

IGNORE_FILE = ".legacyignore"

# Other languages: inventoried (counted, hashed) but not parsed.
EXTRA_LANGUAGES: dict[str, str] = {
    ".js": "javascript",
    ".ts": "typescript",
    ".java": "java",
    ".cs": "csharp",
    ".go": "go",
    ".rb": "ruby",
    ".php": "php",
    ".c": "c",
    ".cpp": "cpp",
    ".h": "c",
    ".hpp": "cpp",
    ".vb": "vb",
}

#: Suffixes of languages that are not legacy languages. Their files are not
#: indexed, and `index` says so.
NOT_LEGACY: dict[str, str] = {
    ".py": "Python",
    ".pyw": "Python",
}


def decode_source(data: bytes) -> str:
    """Decode source bytes: BOM-marked UTF-8/UTF-16 (PowerBuilder exports are
    often UTF-16LE), else UTF-8, else Windows-1252 (common for legacy code)."""
    for bom, enc in (
        (codecs.BOM_UTF8, "utf-8-sig"),
        (codecs.BOM_UTF16_LE, "utf-16"),
        (codecs.BOM_UTF16_BE, "utf-16"),
    ):
        if data.startswith(bom):
            return data.decode(enc, errors="replace")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def read_source(path: Path) -> str:
    return decode_source(path.read_bytes())


def source_lines(path: Path) -> list[str]:
    """Lines of a source file, numbered like the parser numbers them (split
    on newline only, so form feeds and other separators don't shift lines)."""
    lines = [ln.rstrip("\r") for ln in read_source(path).split("\n")]
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def _load_ignore_spec(root: Path) -> pathspec.PathSpec[Any]:
    ignore_path = root / IGNORE_FILE
    patterns: list[str] = []
    if ignore_path.exists():
        lines = ignore_path.read_text(encoding="utf-8").splitlines()
        patterns = [ln for ln in lines if ln.strip() and not ln.startswith("#")]
    # always ignore the .legacy-alchemy state dir itself
    patterns.append(".legacy-alchemy/")
    return pathspec.PathSpec.from_lines("gitignore", patterns)
