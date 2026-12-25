"""What a screen shows about a project before anything is asked."""

from __future__ import annotations

import getpass
import subprocess
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from legacy_alchemy.languages import find_languages
from legacy_alchemy.parsers.project import iter_source_files
from legacy_alchemy.services.query import NoIndex
from legacy_alchemy.services.specs import open_specs


@dataclass(frozen=True)
class Overview:
    #: files per language, the largest first
    languages: dict[str, int]
    #: modules per state, as in `services/specs.py`
    modules: dict[str, int]
    #: files that could not be read completely
    problems: int
    #: language plug-ins that were skipped, and why
    broken: dict[str, str]

    @property
    def files(self) -> int:
        return sum(self.languages.values())


def named(counts: Mapping[str, int]) -> dict[str, int]:
    """With short names, "COBOL" for "COBOL (IBM Enterprise)", most first."""
    known = find_languages().languages
    return {
        known[name].label.split(" (")[0] if name in known else name: n
        for name, n in Counter(counts).most_common()
    }


def overview(legacy_dir: Path) -> Overview | None:
    """None before the first index."""
    try:
        with open_specs(legacy_dir) as views:
            languages = views.graph.stats()["languages"]
            problems = len(views.graph.partial_files())
            broken = find_languages().errors
            return Overview(named(languages), views.counts(), problems, broken)
    except NoIndex:
        return None


def languages_in(folder: Path) -> dict[str, int]:
    """Files per legacy language in *folder*. Reads names only."""
    return named(Counter(language for _, _, language in iter_source_files(folder)))


def author(project: Path) -> str:
    """Who signs an approval: the git user, else the user of the computer."""
    try:
        found = subprocess.run(
            ["git", "config", "user.name"],
            cwd=project,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        ).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        found = ""
    return found or getpass.getuser()
