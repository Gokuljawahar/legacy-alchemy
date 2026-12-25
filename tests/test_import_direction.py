"""Dependency rules between layers (ARCHITECTURE.md section 3).

    interfaces (cli, mcp_server, install, init)
        -> session -> workflow -> services
            -> adapters (parsers, graph, store, cypher ...)
            -> core

A module may import its own layer and the layers below it, never above. `core`
imports only the standard library (tests/core/test_model.py checks that).
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).parents[1] / "src" / "legacy_alchemy"

#: higher number = higher layer
LAYERS = {
    "core": 0,
    "grammars": 1,
    "scanner": 1,
    "languages": 1,
    "parsers": 1,
    "graph": 1,
    "store": 1,
    "cypher": 1,
    "contracts": 1,  # Pydantic models; core stays standard library only
    "services": 2,
    "workflow": 3,  # runners and the LangGraph workflow
    "session": 4,  # the engine; knows no screen
    "tui": 5,
    "cli": 6,
    "mcp_server": 6,
    "install": 5,
    "init": 5,
    "__init__": 5,
}


def _layer_of(name: str) -> str:
    """Top-level part of a module name inside legacy_alchemy."""
    return name.split(".")[0]


def _imports(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            if node.module == "legacy_alchemy":
                out += [a.name for a in node.names]
            elif node.module.startswith("legacy_alchemy."):
                out.append(node.module.removeprefix("legacy_alchemy."))
        elif isinstance(node, ast.Import):
            out += [
                a.name.removeprefix("legacy_alchemy.")
                for a in node.names
                if a.name.startswith("legacy_alchemy.")
            ]
    return out


def test_every_module_has_a_layer() -> None:
    missing = sorted(
        {
            _layer_of(p.relative_to(SRC).with_suffix("").as_posix().replace("/", "."))
            for p in SRC.rglob("*.py")
        }
        - set(LAYERS)
    )
    assert missing == [], "add the new package to LAYERS with its place"


def test_core_never_imports_contracts() -> None:
    """Contracts use Pydantic, so core, which imports only the standard
    library, must not depend on them (ARCHITECTURE.md section 3)."""
    offenders = [
        f"{path.relative_to(SRC).as_posix()} -> {target}"
        for path in sorted((SRC / "core").rglob("*.py"))
        for target in _imports(path)
        if _layer_of(target) == "contracts"
    ]
    assert offenders == []


def test_the_session_knows_no_screen() -> None:
    """The terminal, scripts and tests share it (docs/kiro, prompt 04)."""
    for path in sorted((SRC / "session").rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        for screen in ("textual", "rich", "click"):
            assert f"import {screen}" not in text and f"from {screen}" not in text


def test_no_module_imports_a_higher_layer() -> None:
    offenders: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC).with_suffix("").as_posix().replace("/", ".")
        own = LAYERS[_layer_of(rel)]
        for target in _imports(path):
            if LAYERS.get(_layer_of(target), -1) > own:
                offenders.append(f"{rel} -> {target}")
    assert offenders == []
