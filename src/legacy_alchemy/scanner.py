"""File scanner — walks a source directory and collects file metadata.

Respects .legacyignore rules (pathspec gitignore semantics).

Languages come from languages/catalog.toml (legacy languages, parsed with
tree-sitter grammars) plus Python (parsed with the standard ``ast`` module).
When several catalog languages share an extension, the first whose
``content_pattern`` matches the start of the file wins.
"""

from __future__ import annotations

import codecs
import hashlib
import re
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

import pathspec

from legacy_alchemy import grammars
from legacy_alchemy.parsing import ParsedFile, parse

IGNORE_FILE = ".legacyignore"

# Languages outside the catalog. Python is parsed with ``ast``; the others are
# inventoried (counted, hashed) but not parsed.
EXTRA_LANGUAGES: dict[str, str] = {
    ".py":   "python",
    ".js":   "javascript",
    ".ts":   "typescript",
    ".java": "java",
    ".cs":   "csharp",
    ".go":   "go",
    ".rb":   "ruby",
    ".php":  "php",
    ".c":    "c",
    ".cpp":  "cpp",
    ".h":    "c",
    ".hpp":  "cpp",
    ".vb":   "vb",
}

_HEAD_BYTES = 4096


@cache
def _content_patterns() -> dict[str, re.Pattern[str]]:
    return {lid: re.compile(spec.content_pattern)
            for lid, spec in grammars.catalog().languages.items()
            if spec.content_pattern}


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
    for bom, enc in ((codecs.BOM_UTF8, "utf-8-sig"), (codecs.BOM_UTF16_LE, "utf-16"),
                     (codecs.BOM_UTF16_BE, "utf-16")):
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


@dataclass
class FileNode:
    """Represents a single source file discovered during scanning."""

    path: Path                           # absolute path
    relative_path: str                   # relative to project root
    language: str                        # detected language
    size_bytes: int
    sha256: str
    symbols: list[str] = field(default_factory=list)   # qualified names (all defs)
    imports: list[str] = field(default_factory=list)   # raw import strings
    lines: int = 0
    parsed: ParsedFile = field(default_factory=ParsedFile)  # full structural facts

    def to_dict(self) -> dict:
        return {
            "path": str(self.path),
            "relative_path": self.relative_path,
            "language": self.language,
            "size_bytes": self.size_bytes,
            "sha256": self.sha256,
            "symbols": self.symbols,
            "imports": self.imports,
            "lines": self.lines,
            "parsed": self.parsed.to_dict(),
        }

    @classmethod
    def from_dict(cls, d: dict) -> "FileNode":
        return cls(
            path=Path(d["path"]),
            relative_path=d["relative_path"],
            language=d["language"],
            size_bytes=d["size_bytes"],
            sha256=d["sha256"],
            symbols=d.get("symbols", []),
            imports=d.get("imports", []),
            lines=d.get("lines", 0),
            parsed=ParsedFile.from_dict(d.get("parsed", {})),
        )


_SYNTAX_LINE = re.compile(r"line (\d+)")


def parse_problem(parsed: ParsedFile) -> str:
    """Why a file's symbols may be incomplete, or "" when it parsed cleanly.

    Interim: `analyze` records this so `ask` can say a file's symbols are
    unknown rather than absent (until T8 stores parse status with the file).

    - Python syntax error: "SyntaxError at line 3".
    - Tree-sitter ERROR nodes: "parse errors on 12 line(s)".
    - Not parsed because of a fatal problem (grammar not built, query broken):
      "not parsed: <reason>".
    - A language with no grammar at all (inventoried only) is not a problem
      of this kind and returns "".
    """
    if parsed.error.startswith("SyntaxError"):
        found = _SYNTAX_LINE.search(parsed.error)
        return f"SyntaxError at line {found.group(1)}" if found else "SyntaxError"
    if parsed.error:
        return f"not parsed: {parsed.error}"
    if parsed.parsed and parsed.error_lines:
        return f"parse errors on {parsed.error_lines} line(s)"
    return ""


def _load_ignore_spec(root: Path) -> pathspec.PathSpec:
    ignore_path = root / IGNORE_FILE
    patterns: list[str] = []
    if ignore_path.exists():
        lines = ignore_path.read_text().splitlines()
        patterns = [l for l in lines if l.strip() and not l.startswith("#")]
    # always ignore the .legacy-alchemy state dir itself
    patterns.append(".legacy-alchemy/")
    return pathspec.PathSpec.from_lines("gitignore", patterns)


def scan(root: Path) -> list[FileNode]:
    """Walk *root* and return a FileNode for every recognised source file."""
    spec = _load_ignore_spec(root)
    nodes: list[FileNode] = []

    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        if spec.match_file(rel):
            continue
        data = path.read_bytes()
        source = decode_source(data)
        lang = detect_language(path, source[:_HEAD_BYTES])
        if lang is None:
            continue

        lines = source.count("\n") + 1
        sha = hashlib.sha256(data).hexdigest()

        parsed = parse(lang, source)

        nodes.append(
            FileNode(
                path=path,
                relative_path=rel,
                language=lang,
                size_bytes=path.stat().st_size,
                sha256=sha,
                symbols=[s.qualname for s in parsed.symbols],
                imports=[i.raw for i in parsed.imports],
                lines=lines,
                parsed=parsed,
            )
        )

    return nodes
