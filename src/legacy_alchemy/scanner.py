"""Reading source files: `.legacyignore`, decoding and language detection.

Walking and parsing live in `parsers/project.py`; this module holds the
helpers they and the source readers share.

- `.legacyignore` uses pathspec gitignore semantics.
- `decode_source` handles UTF-8 and UTF-16 byte order marks (PowerBuilder
  exports), then UTF-8, then Windows-1252.
- When several catalog languages share an extension, the first whose
  ``content_pattern`` matches the start of the file wins.
"""

from __future__ import annotations

import codecs
import re
from functools import cache
from pathlib import Path
from typing import Any

import pathspec

from legacy_alchemy import grammars

IGNORE_FILE = ".legacyignore"

# Languages outside the catalog. Python is parsed with ``ast``; the others are
# inventoried (counted, hashed) but not parsed.
EXTRA_LANGUAGES: dict[str, str] = {
    ".py": "python",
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

_HEAD_BYTES = 4096


@cache
def _content_patterns() -> dict[str, re.Pattern[str]]:
    return {
        lid: re.compile(spec.content_pattern)
        for lid, spec in grammars.catalog().languages.items()
        if spec.content_pattern
    }


def detect_language(path: Path, head: str) -> str | None:
    """Language id for *path* (``head`` = first few KB of its text), or None."""
    candidates = grammars.catalog().by_extension().get(path.suffix.lower(), [])
    if len(candidates) > 1:
        patterns = _content_patterns()
        for lid in candidates:
            pat = patterns.get(lid)
            if pat is not None and pat.search(head):
                return lid
        unpatterned = [lid for lid in candidates if lid not in patterns]
        return unpatterned[0] if unpatterned else candidates[0]
    if candidates:
        return candidates[0]
    return EXTRA_LANGUAGES.get(path.suffix.lower())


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
