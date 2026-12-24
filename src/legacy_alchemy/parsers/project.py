"""Project driver: walk a directory and parse every recognised file.

The framework owns walking, `.legacyignore`, hashing and decoding. Parsers see
only `(relative_path, text)`.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from pathlib import Path

from legacy_alchemy.parsers.base import ParsedFile, ParsedProject
from legacy_alchemy.parsers.languages._extensions import NOT_LEGACY
from legacy_alchemy.parsers.lookup import language_for, parse_bytes
from legacy_alchemy.parsers.registry import ParserRegistry, default_registry

# One implementation of `.legacyignore` for the scanner and this layer.
from legacy_alchemy.scanner import _load_ignore_spec


def iter_source_files(
    root: Path, registry: ParserRegistry | None = None
) -> Iterator[tuple[Path, str, str]]:
    """Yield `(absolute_path, relative_path, language)` for each recognised file.

    Sorted by path. Honours `.legacyignore` exactly as the scanner does. The
    language comes from this layer's registry and extension table, which can
    differ from the scanner's catalog until the tree-sitter languages are
    wrapped as `LanguageParser`s.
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


def not_legacy_files(root: Path) -> dict[str, str]:
    """`relative_path -> language name` for files of a language that is not a
    legacy language (Python). They are not indexed. Honours `.legacyignore`."""
    spec = _load_ignore_spec(root)
    found: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        name = NOT_LEGACY.get(path.suffix.lower())
        if name is None or not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        if not spec.match_file(rel):
            found[rel] = name
    return found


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
        unparsed_languages=tuple(sorted(unparsed)),
        parser_versions={p.language: p.version for p in reg.all_parsers()},
    )
