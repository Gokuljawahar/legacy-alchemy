"""The Archaeologist agent.

Queries the code graph to map system boundaries:
  - What does each module export?
  - Who depends on it?
  - What architectural role does it play (hub, leaf, entry point)?

Produces a human-readable summary for every module and classifies it
into an architectural tier (data, service, controller, utility, entry).

No LLM calls are made here — the Archaeologist is a deterministic
structural analyser. When an LLM backend is wired in, replace
`_summarise()` with an LLM call that receives the graph context as a
structured prompt.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from legacy_alchemy.graph import CodeGraph
from legacy_alchemy.state import MigrationState, ModuleStatus

# Heuristic keyword → architectural tier mapping
_TIER_HINTS: dict[str, str] = {
    "model":      "data",
    "schema":     "data",
    "entity":     "data",
    "migration":  "data",
    "repository": "data",
    "dao":        "data",
    "service":    "service",
    "manager":    "service",
    "handler":    "service",
    "processor":  "service",
    "controller": "controller",
    "view":       "controller",
    "router":     "controller",
    "route":      "controller",
    "api":        "controller",
    "endpoint":   "controller",
    "util":       "utility",
    "helper":     "utility",
    "common":     "utility",
    "shared":     "utility",
    "config":     "config",
    "settings":   "config",
    "main":       "entry",
    "app":        "entry",
    "server":     "entry",
    "cli":        "entry",
    "test":       "test",
    "spec":       "test",
}


def _classify_tier(relative_path: str, symbols: list[str]) -> str:
    parts = relative_path.lower().replace("/", "_").replace(".", "_").split("_")
    for part in parts:
        if part in _TIER_HINTS:
            return _TIER_HINTS[part]
    for sym in symbols:
        sym_lower = sym.lower()
        for hint, tier in _TIER_HINTS.items():
            if hint in sym_lower:
                return tier
    return "unknown"


def _summarise(
    file_meta: dict[str, Any],
    deps: list[str],
    dependents: list[str],
    tier: str,
) -> str:
    path = file_meta.get("relative_path", "?")
    lang = file_meta.get("language", "unknown")
    lines = file_meta.get("lines", 0)
    symbols = file_meta.get("symbols", [])
    sym_str = ", ".join(symbols[:8]) + ("…" if len(symbols) > 8 else "")

    dep_str = (
        ", ".join(Path(d).stem for d in deps[:5]) + ("…" if len(deps) > 5 else "")
        if deps else "none"
    )
    dep_on_str = (
        ", ".join(Path(d).stem for d in dependents[:5]) + ("…" if len(dependents) > 5 else "")
        if dependents else "none"
    )

    return (
        f"[{tier.upper()}] {path} ({lang}, {lines} lines)\n"
        f"  Symbols  : {sym_str or 'none detected'}\n"
        f"  Imports  : {dep_str}\n"
        f"  Used by  : {dep_on_str}\n"
        f"  Tier     : {tier}"
    )


def run(graph: CodeGraph, state: MigrationState) -> int:
    """Analyse all PENDING modules and update state with structural summaries.

    Returns the number of modules processed.
    """
    pending = state.modules_by_status(ModuleStatus.PENDING)
    hub_set = {path for path, _ in graph.hub_files(top_n=20)}
    processed = 0

    for mod in pending:
        state.set_module_status(mod.relative_path, ModuleStatus.ANALYZING)

        file_meta = graph.file_meta(mod.relative_path) or {
            "relative_path": mod.relative_path, "language": mod.language,
            "lines": 0, "symbols": [], "imports": [],
        }

        deps       = graph.dependencies_of(mod.relative_path)
        dependents = graph.dependents_of(mod.relative_path)
        symbols    = file_meta.get("symbols", [])
        tier       = _classify_tier(mod.relative_path, symbols)

        # Promote hub files explicitly
        if mod.relative_path in hub_set and tier == "unknown":
            tier = "hub"

        summary = _summarise(file_meta, deps, dependents, tier)
        state.set_module_status(
            mod.relative_path,
            ModuleStatus.ANALYZED,
            summary=summary,
        )
        processed += 1

    return processed
