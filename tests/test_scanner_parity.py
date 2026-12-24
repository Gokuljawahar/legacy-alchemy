"""File discovery on a fixed tree, and where `ast` may be used.

History: this file held a golden of `scanner.scan()`. Task 12 deleted that
function with the old parser; discovery is `parsers.project.parse_project`,
whose parsing is covered by the conformance suite.
"""

from __future__ import annotations

import ast
from pathlib import Path

from legacy_alchemy.parsers.project import parse_project

HERE = Path(__file__).parent
ROOT = HERE.parent


def test_ignored_and_unrecognised_files_are_skipped() -> None:
    paths = [f.path for f in parse_project(HERE / "fixtures" / "scanner_parity").files]
    assert "skipped/hidden.tl" not in paths
    assert "pkg/core.tl" in paths and "pkg/broken.tl" in paths
    assert "web/app.js" in paths


def test_ast_is_only_used_inside_the_parser_package() -> None:
    """R1.7: structure comes from parsers. Nothing else parses source with `ast`."""
    offenders = []
    for path in sorted((ROOT / "src").rglob("*.py")):
        rel = path.relative_to(ROOT / "src")
        if "parsers" in rel.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            if "ast" in names:
                offenders.append(str(path.relative_to(ROOT)))
    assert offenders == []
