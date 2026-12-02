"""File scanner — walks a source directory and collects file metadata.

Respects .legacyignore rules (pathspec gitignore semantics).
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pathspec

from legacy_alchemy.parsers.base import ParsedFile
from legacy_alchemy.parsers.languages._extensions import EXTENSION_LANGUAGES
from legacy_alchemy.parsers.lookup import language_for, parse_bytes
from legacy_alchemy.parsers.registry import ParserRegistry

IGNORE_FILE = ".legacyignore"

# Suffix -> language for every recognised file. Lives with the parsers now;
# kept under its old name for callers that import it from here.
SUPPORTED_LANGUAGES: dict[str, str] = EXTENSION_LANGUAGES


@dataclass
class FileNode:
    """Represents a single source file discovered during scanning."""

    path: Path  # absolute path
    relative_path: str  # relative to project root
    language: str  # detected language
    size_bytes: int
    sha256: str
    symbols: list[str] = field(default_factory=list)  # top-level names
    imports: list[str] = field(default_factory=list)  # raw import strings
    lines: int = 0
    #: e.g. "SyntaxError at line 3" when the parser could not read the file.
    #: Not part of to_dict/from_dict: an interim carrier until T8 stores
    #: parse_status and diagnostics with the file.
    parse_error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": str(self.path),
            "relative_path": self.relative_path,
            "language": self.language,
            "size_bytes": self.size_bytes,
            "sha256": self.sha256,
            "symbols": self.symbols,
            "imports": self.imports,
            "lines": self.lines,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> FileNode:
        return cls(
            path=Path(d["path"]),
            relative_path=d["relative_path"],
            language=d["language"],
            size_bytes=d["size_bytes"],
            sha256=d["sha256"],
            symbols=d.get("symbols", []),
            imports=d.get("imports", []),
            lines=d.get("lines", 0),
        )


def _load_ignore_spec(root: Path) -> pathspec.PathSpec[Any]:
    ignore_path = root / IGNORE_FILE
    patterns: list[str] = []
    if ignore_path.exists():
        lines = ignore_path.read_text().splitlines()
        patterns = [ln for ln in lines if ln.strip() and not ln.startswith("#")]
    # always ignore the .legacy-alchemy state dir itself
    patterns.append(".legacy-alchemy/")
    return pathspec.PathSpec.from_lines("gitignore", patterns)


def _symbols_and_imports(parsed: ParsedFile) -> tuple[list[str], list[str]]:
    """Top-level symbol names and import targets, as `FileNode` has always held them.

    Symbols are the module's direct functions and classes. Imports are the
    module-body import statements only: imports inside functions, classes, `if`
    or `try` blocks are not included, and `from . import x` contributes "".
    """
    module = next((e for e in parsed.entities if e.kind == "module"), None)
    symbols = [
        e.name
        for e in parsed.entities
        if module is not None
        and e.parent == module.qualified_name
        and e.kind in ("function", "class")
    ]
    imports = [i.target for i in parsed.imports if i.top_level]
    return symbols, imports


def _parse_error(parsed: ParsedFile) -> str:
    """Short description of the first parse diagnostic, or "" if the file parsed."""
    if not parsed.diagnostics:
        return ""
    first = parsed.diagnostics[0]
    kind = first.message.split(":", 1)[0]
    return f"{kind} at line {first.line}" if first.line else kind


def iter_source_files(
    root: Path, registry: ParserRegistry | None = None
) -> Iterator[tuple[Path, str, str]]:
    """Yield `(absolute_path, relative_path, language)` for each recognised file.

    Sorted by path. Honours `.legacyignore`. Shared by `scan` and `parse_project`
    so both see the same files.
    """
    spec = _load_ignore_spec(root)
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        if spec.match_file(rel):
            continue
        language = language_for(rel, registry)
        if language is None:
            continue
        yield path, rel, language


def scan(root: Path) -> list[FileNode]:
    """Walk *root* and return a FileNode for every recognised source file."""
    nodes: list[FileNode] = []
    for path, rel, lang in iter_source_files(root):
        raw = path.read_bytes()
        symbols: list[str] = []
        imports: list[str] = []
        parsed = parse_bytes(rel, raw)
        parse_error = ""
        if parsed is not None:
            symbols, imports = _symbols_and_imports(parsed)
            parse_error = _parse_error(parsed)
        nodes.append(
            FileNode(
                path=path,
                relative_path=rel,
                language=lang,
                size_bytes=path.stat().st_size,
                sha256=hashlib.sha256(raw).hexdigest(),
                symbols=symbols,
                imports=imports,
                lines=raw.decode("utf-8", errors="replace").count("\n") + 1,
                parse_error=parse_error,
            )
        )
    return nodes
