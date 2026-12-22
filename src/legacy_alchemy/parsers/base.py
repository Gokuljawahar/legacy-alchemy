"""Parse model and the `LanguageParser` interface (re-exported from core).

The model lives in `legacy_alchemy.core.model`, the only model every language
produces. This module keeps the names existing parsers and the resolver import.

Parsers are deterministic: given the same source text they return the same
`ParsedFile`. They return names exactly as written (`callee_text`, import
targets, base classes). Turning those into edges between entities is the
resolver's job, so each language parser stays small.
"""

from __future__ import annotations

from legacy_alchemy.core.model import (
    DYNAMIC_CALLEE,
    CallSite,
    Diagnostic,
    Entity,
    EntityKind,
    ImportRef,
    LanguageParser,
    ParsedFile,
    ParsedProject,
    Span,
)

__all__ = [
    "DYNAMIC_CALLEE",
    "CallSite",
    "Diagnostic",
    "Entity",
    "EntityKind",
    "ImportRef",
    "LanguageParser",
    "ParsedFile",
    "ParsedProject",
    "Span",
]
