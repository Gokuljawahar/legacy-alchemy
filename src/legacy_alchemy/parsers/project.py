"""Project driver: walk a directory and parse every recognised file.

The framework owns walking, `.legacyignore`, hashing and decoding. Parsers see
only `(relative_path, text)`.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from legacy_alchemy.parsers.base import ParsedFile, ParsedProject
from legacy_alchemy.parsers.lookup import parse_bytes
from legacy_alchemy.parsers.registry import ParserRegistry, default_registry
from legacy_alchemy.scanner import iter_source_files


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
