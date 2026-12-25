"""Languages are plug-ins: one folder each.

A folder holds `language.toml` (settings and the pinned grammar), an optional
`query.scm` (what the parser extracts) and an optional `resolver.py` (a class
named `Resolver`: the language's own rules for turning names into edges; its
`languages` attribute is set to the folder's language).
The folders in this package are found first; then every module named by the
`legacy_alchemy.languages` entry point group is used as a folder too.

A folder that cannot be read is skipped. Its reason is in `Found.errors`, and
the other languages still work.
"""

from __future__ import annotations

import hashlib
import importlib
import tomllib
from dataclasses import dataclass
from functools import cache
from importlib import metadata
from pathlib import Path
from typing import Any

from legacy_alchemy.grammars import GrammarSpec

ENTRY_POINT_GROUP = "legacy_alchemy.languages"
_SETTINGS = frozenset(
    {
        "id",
        "label",
        "family",
        "extensions",
        "case_insensitive",
        "status",
        "notes",
        "content_pattern",
        "blank_leading_lines",
        "included_only",
        "grammar",
    }
)


@dataclass(frozen=True)
class Language:
    id: str
    label: str
    family: str
    extensions: tuple[str, ...]
    folder: Path
    grammar: GrammarSpec | None = None  # None: files are listed, not parsed
    query: str = ""  # text of query.scm
    resolver: Any = None  # a `ResolverStrategy`, from resolver.py
    case_insensitive: bool = True
    status: str = "experimental"  # validated | beta | experimental
    notes: str = ""
    content_pattern: str = ""  # regex on the first 4 KB, for shared extensions
    # regex: leading lines that match are blanked before parsing (COBOL CBL
    # and PROCESS compiler options); the first line that does not match ends it
    blank_leading_lines: str = ""
    #: its files are only included by others (copybooks): context for a
    #: spec, never a module of their own
    included_only: bool = False
    #: changes whenever language.toml or query.scm changes, so cached facts
    #: are parsed again
    version: str = ""


@dataclass(frozen=True)
class Found:
    languages: dict[str, Language]
    errors: dict[str, str]  # folder or entry point -> why it was skipped


def load(folder: Path, module: str) -> Language:
    """The language in *folder*; *module* is its import name (for resolver.py)."""
    settings_text = (folder / "language.toml").read_text(encoding="utf-8")
    settings = tomllib.loads(settings_text)
    unknown = set(settings) - _SETTINGS
    if unknown:
        raise ValueError(f"unknown settings in language.toml: {sorted(unknown)}")
    grammar_entry = settings.pop("grammar", None)
    grammar = GrammarSpec(**grammar_entry) if grammar_entry else None
    query_path = folder / "query.scm"
    query = query_path.read_text(encoding="utf-8") if query_path.is_file() else ""
    resolver = None
    if (folder / "resolver.py").is_file():
        resolver = importlib.import_module(f"{module}.resolver").Resolver()
    settings.setdefault("id", folder.name)
    if resolver is not None:  # the folder names the language, not the code
        resolver.languages = (settings["id"],)
    settings["extensions"] = tuple(e.lower() for e in settings.get("extensions", ()))
    digest = hashlib.sha256((settings_text + "\0" + query).encode("utf-8"))
    return Language(
        folder=folder,
        grammar=grammar,
        query=query,
        resolver=resolver,
        version=digest.hexdigest()[:12],
        **settings,
    )


def _candidates() -> list[tuple[str, Path, str]]:
    """(label for errors, folder, module name) for every language folder."""
    here = Path(__file__).parent
    found = [
        (d.name, d, f"{__name__}.{d.name}")
        for d in sorted(here.iterdir())
        if (d / "language.toml").is_file()
    ]
    for ep in sorted(
        metadata.entry_points(group=ENTRY_POINT_GROUP), key=lambda e: e.name
    ):
        label = f"entry point {ep.name}"
        try:
            module = ep.load()
            found.append((label, Path(module.__file__).parent, module.__name__))
        except Exception as exc:  # a broken plug-in must not break the others
            found.append((label, Path(), f"!{type(exc).__name__}: {exc}"))
    return found


@cache
def find_languages() -> Found:
    languages: dict[str, Language] = {}
    errors: dict[str, str] = {}
    for label, folder, module in _candidates():
        if module.startswith("!"):
            errors[label] = module[1:]
            continue
        try:
            lang = load(folder, module)
        except Exception as exc:
            errors[label] = f"{type(exc).__name__}: {exc}"
            continue
        if lang.id in languages:
            errors[label] = f"language {lang.id!r} is already defined"
            continue
        languages[lang.id] = lang
    return Found(languages, errors)
