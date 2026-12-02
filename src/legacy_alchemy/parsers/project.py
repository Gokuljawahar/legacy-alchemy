"""Project driver: walk a directory, parse every file, collect dependencies.

The framework owns walking, `.legacyignore`, hashing and decoding. Parsers see
only `(relative_path, text)`.
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path, PurePosixPath

from legacy_alchemy.parsers.base import (
    Dependency,
    DependencyKind,
    ParsedFile,
    ParsedProject,
)
from legacy_alchemy.parsers.lookup import parse_bytes
from legacy_alchemy.parsers.registry import ParserRegistry, default_registry
from legacy_alchemy.scanner import iter_source_files


def _classify(target_top: str, level: int, internal_names: set[str]) -> DependencyKind:
    if level > 0:
        return "internal"
    if not target_top:
        return "unknown"
    if target_top in internal_names:
        return "internal"
    if target_top in sys.stdlib_module_names:
        return "stdlib"
    return "third_party"


def _internal_names(paths: list[str]) -> set[str]:
    """Every directory name and file stem in the project.

    A coarse test: an import whose first component equals one of these is
    called internal. The resolver (T5) does exact module resolution.
    """
    names: set[str] = set()
    for p in paths:
        parts = PurePosixPath(p).parts
        names.update(parts[:-1])
        names.add(PurePosixPath(p).stem)
    names.discard("__init__")
    return names


def _dependencies(files: list[ParsedFile]) -> tuple[Dependency, ...]:
    internal = _internal_names([f.path for f in files])
    found: set[tuple[str, str, DependencyKind]] = set()
    for f in files:
        for imp in f.imports:
            if imp.level > 0:
                top = imp.target.split(".")[0] if imp.target else ""
                found.add((f.path, top or ".", "internal"))
                continue
            top = imp.target.split(".")[0]
            found.add((f.path, top or "?", _classify(top, 0, internal)))
    return tuple(Dependency(s, t, k) for s, t, k in sorted(found))


def parse_project(root: Path, registry: ParserRegistry | None = None) -> ParsedProject:
    """Parse every recognised, non-ignored file under *root*."""
    reg = registry or default_registry()
    parsed_files: list[ParsedFile] = []
    unparsed: set[str] = set()
    for path, rel, language in iter_source_files(root, reg):
        raw = path.read_bytes()
        parsed = parse_bytes(rel, raw, reg)
        if parsed is None:
            unparsed.add(language)
            parsed = ParsedFile(
                path=rel,
                language=language,
                lines=raw.decode("utf-8", errors="replace").count("\n") + 1,
                sha256=hashlib.sha256(raw).hexdigest(),
            )
        parsed_files.append(parsed)
    return ParsedProject(
        root=str(root),
        files=tuple(parsed_files),
        dependencies=_dependencies(parsed_files),
        unparsed_languages=tuple(sorted(unparsed)),
        parser_versions={p.language: p.version for p in reg.all_parsers()},
    )
