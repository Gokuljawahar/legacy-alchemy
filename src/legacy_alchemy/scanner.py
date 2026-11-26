"""File scanner — walks a source directory and collects file metadata.

Respects .legacyignore rules (pathspec gitignore semantics).
"""

from __future__ import annotations

import ast
import hashlib
from dataclasses import dataclass, field
from pathlib import Path

import pathspec

IGNORE_FILE = ".legacyignore"

# Languages we know how to parse structurally
SUPPORTED_LANGUAGES: dict[str, str] = {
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
    ".cob":  "cobol",
    ".cbl":  "cobol",
}


@dataclass
class FileNode:
    """Represents a single source file discovered during scanning."""

    path: Path                           # absolute path
    relative_path: str                   # relative to project root
    language: str                        # detected language
    size_bytes: int
    sha256: str
    symbols: list[str] = field(default_factory=list)   # top-level names
    imports: list[str] = field(default_factory=list)   # raw import strings
    lines: int = 0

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
        )


def _load_ignore_spec(root: Path) -> pathspec.PathSpec:
    ignore_path = root / IGNORE_FILE
    patterns: list[str] = []
    if ignore_path.exists():
        lines = ignore_path.read_text().splitlines()
        patterns = [l for l in lines if l.strip() and not l.startswith("#")]
    # always ignore the .legacy-alchemy state dir itself
    patterns.append(".legacy-alchemy/")
    return pathspec.PathSpec.from_lines("gitignore", patterns)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def _extract_python_symbols(source: str) -> tuple[list[str], list[str]]:
    """Return (top_level_symbol_names, import_strings) for a Python source."""
    symbols: list[str] = []
    imports: list[str] = []
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return symbols, imports

    for node in ast.iter_child_nodes(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            symbols.append(node.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                imports.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            imports.append(module)
    return symbols, imports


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
        lang = SUPPORTED_LANGUAGES.get(path.suffix.lower())
        if lang is None:
            continue

        source = path.read_text(errors="replace")
        lines = source.count("\n") + 1
        sha = _sha256(path)

        symbols: list[str] = []
        imports: list[str] = []
        if lang == "python":
            symbols, imports = _extract_python_symbols(source)

        nodes.append(
            FileNode(
                path=path,
                relative_path=rel,
                language=lang,
                size_bytes=path.stat().st_size,
                sha256=sha,
                symbols=symbols,
                imports=imports,
                lines=lines,
            )
        )

    return nodes
