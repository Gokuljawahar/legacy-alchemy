"""File suffix to language id for every language the scanner recognises.

A language listed here but without a registered parser is scanned (hashed,
counted) and reported as "unparsed". Moved from `scanner.SUPPORTED_LANGUAGES`.
"""

from __future__ import annotations

EXTENSION_LANGUAGES: dict[str, str] = {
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
    ".cob": "cobol",
    ".cbl": "cobol",
}

#: Suffixes of languages that are not legacy languages. Their files are not
#: indexed, and `index` says so (prompt 02b removed Python).
NOT_LEGACY: dict[str, str] = {
    ".py": "Python",
    ".pyw": "Python",
}
