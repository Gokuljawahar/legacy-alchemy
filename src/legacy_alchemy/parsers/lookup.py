"""Per-file helpers shared by the scanner and the project driver.

Kept apart from `project.py` so the scanner can use them without a cycle.
"""

from __future__ import annotations

import dataclasses
import hashlib
from pathlib import PurePosixPath

from legacy_alchemy import grammars
from legacy_alchemy.parsers.base import ParsedFile
from legacy_alchemy.parsers.languages._extensions import EXTENSION_LANGUAGES
from legacy_alchemy.parsers.registry import ParserRegistry, default_registry
from legacy_alchemy.scanner import decode_source


def language_for(path: str, registry: ParserRegistry | None = None) -> str | None:
    """Language of *path*: a registered parser wins, then the extension table."""
    reg = registry or default_registry()
    parser = reg.get_parser_for(path)
    if parser is not None:
        return parser.language
    suffix = PurePosixPath(path).suffix.lower()
    known = EXTENSION_LANGUAGES.get(suffix)
    if known is not None:
        return known
    # Catalog languages without a parser (copybooks, JCL ...) are still listed,
    # so their files exist as nodes (a COPY can then resolve to one).
    for spec in sorted(grammars.catalog().languages.values(), key=lambda s: s.id):
        if suffix in (e.lower() for e in spec.extensions):
            return spec.id
    return None


def parse_bytes(
    relative_path: str, raw: bytes, registry: ParserRegistry | None = None
) -> ParsedFile | None:
    """Parse one file's bytes, or return None if no parser handles its suffix.

    Decoding follows `scanner.decode_source`: a UTF-8 or UTF-16 byte order mark
    (PowerBuilder exports), else UTF-8, else Windows-1252. The sha256 is taken
    from the raw bytes.
    """
    reg = registry or default_registry()
    parser = reg.get_parser_for(relative_path)
    if parser is None:
        return None
    parsed = parser.parse_file(relative_path, decode_source(raw))
    return dataclasses.replace(parsed, sha256=hashlib.sha256(raw).hexdigest())
