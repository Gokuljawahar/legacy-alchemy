"""Legacy Alchemy MCP Server.

Exposes the full pipeline as MCP tools so Kiro agents can call them
directly from chat without leaving the IDE.

Tools exposed:
  la_init          — initialise a legacy-alchemy project in a directory
  la_analyze       — run the full multi-agent pipeline on a source tree
  la_status        — return migration progress as structured JSON
  la_spec_list     — list all generated spec files
  la_spec_read     — read a specific spec by name
  la_graph_stats   — return graph statistics (file count, language breakdown, hubs)
  la_graph_query   — query the graph (dependencies/dependents of a file)

Usage:
  Started automatically by Kiro via .kiro/settings/mcp.json.
  Transport: stdio (default for local MCP servers).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from legacy_alchemy import __version__
from legacy_alchemy.graph import GRAPH_FILE, CodeGraph
from legacy_alchemy.init import LEGACY_DIR, is_initialized, run_init
from legacy_alchemy.state import DB_FILE, MigrationState

mcp = MCPServer(
    name="legacy-alchemy",
    version=__version__,
    instructions=(
        "Legacy Alchemy analyses legacy source code and produces "
        "Language-Agnostic Specs (LAS). "
        "Call la_init to set up a project, then la_analyze to run the pipeline. "
        "Use la_status to track progress and la_spec_read to inspect output."
    ),
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _legacy_dir(directory: str) -> Path:
    return Path(directory).resolve() / LEGACY_DIR


def _load_state(directory: str) -> MigrationState | None:
    ld = _legacy_dir(directory)
    if not (ld / DB_FILE).exists():
        return None
    state = MigrationState()
    state.load(ld)
    return state


def _load_graph(directory: str) -> CodeGraph | None:
    ld = _legacy_dir(directory)
    if not (ld / GRAPH_FILE).exists():
        return None
    g = CodeGraph()
    g.load_readonly(ld)
    return g


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------


@mcp.tool(
    description=(
        "Initialise a legacy-alchemy project. "
        "Creates .legacy-alchemy/config.toml and .legacyignore, like `git init`."
    )
)
def la_init(
    directory: str,
    name: str = "",
    description: str = "",
    force: bool = False,
) -> str:
    """Args:
    directory:   Absolute path to the project root.
    name:        Project name (defaults to directory name).
    description: Short description stored in config.
    force:       Re-initialise even if already set up.
    """
    try:
        import contextlib
        import io

        # run_init uses Rich console output; suppress it in MCP context
        with contextlib.redirect_stdout(io.StringIO()):
            run_init(
                directory=directory,
                name=name or None,
                description=description,
                force=force,
            )
        return f"Initialised legacy-alchemy project at {directory}"
    except SystemExit:
        return f"Already initialised at {directory}. Use force=True to reinitialise."
    except Exception as exc:
        return f"Error: {exc}"


@mcp.tool(
    description=(
        "Run the full multi-agent analysis pipeline on a source tree. "
        "Stages: Scan → Graph → Archaeologist → Logic Miner → Spec Writer. "
        "Fully resumable — re-running continues from where it left off."
    )
)
def la_analyze(
    directory: str,
    source: str = "",
    force: bool = False,
) -> str:
    """Args:
    directory: Absolute path to the initialised project root.
    source:    Sub-directory containing legacy source code (defaults to directory).
    force:     Re-run even if the pipeline already completed.
    """
    cwd = Path(directory).resolve()
    if not is_initialized(cwd):
        return f"Error: {directory} is not initialised. Run la_init first."

    legacy_dir = cwd / LEGACY_DIR
    # A relative `source` is relative to the project directory, not to the
    # server process's working directory. An absolute `source` is used as is.
    source_root = (cwd / source).resolve() if source else cwd

    from legacy_alchemy.agents.orchestrator import run_pipeline

    state = run_pipeline(source_root, legacy_dir, force=force)

    prog = state.progress()
    return json.dumps(
        {
            "pipeline_status": state.pipeline_status.value,
            "source_root": str(source_root),
            "progress": prog,
            "specs_dir": str(legacy_dir / "specs"),
        },
        indent=2,
    )


@mcp.tool(
    description=(
        "Return migration progress as structured JSON. "
        "Shows per-module status, inferred business rules, and spec locations."
    )
)
def la_status(directory: str) -> str:
    """Args:
    directory: Absolute path to the initialised project root.
    """
    state = _load_state(directory)
    if state is None:
        return json.dumps({"error": "No pipeline state found. Run la_analyze first."})

    modules = []
    for rel, mod in state.modules.items():
        modules.append(
            {
                "path": rel,
                "language": mod.language,
                "status": mod.status.value,
                "rules_count": len(mod.business_rules),
                "business_rules": mod.business_rules,
                "has_spec": bool(mod.spec_path),
                "spec_path": mod.spec_path,
                "summary_first_line": mod.summary.splitlines()[0]
                if mod.summary
                else "",
            }
        )

    return json.dumps(
        {
            "pipeline_status": state.pipeline_status.value,
            "source_root": state.source_root,
            "started_at": state.started_at,
            "completed_at": state.completed_at,
            "progress": state.progress(),
            "modules": modules,
        },
        indent=2,
    )


@mcp.tool(description="List all generated Language-Agnostic Spec files.")
def la_spec_list(directory: str) -> str:
    """Args:
    directory: Absolute path to the initialised project root.
    """
    specs_dir = _legacy_dir(directory) / "specs"
    if not specs_dir.exists():
        return json.dumps({"error": "No specs generated yet. Run la_analyze first."})

    specs = [
        {"name": f.name, "size_bytes": f.stat().st_size}
        for f in sorted(specs_dir.glob("*.md"))
    ]
    return json.dumps(
        {"specs_dir": str(specs_dir), "count": len(specs), "specs": specs}, indent=2
    )


@mcp.tool(
    description=(
        "Read the full content of a specific Language-Agnostic Spec. "
        "Get the spec name from la_spec_list."
    )
)
def la_spec_read(directory: str, spec_name: str) -> str:
    """Args:
    directory: Absolute path to the initialised project root.
    spec_name: Filename from la_spec_list (with or without .md).
    """
    specs_dir = _legacy_dir(directory) / "specs"
    name = spec_name if spec_name.endswith(".md") else spec_name + ".md"
    path = specs_dir / name

    if not path.exists():
        available = (
            [f.name for f in specs_dir.glob("*.md")] if specs_dir.exists() else []
        )
        return f"Spec '{name}' not found. Available: {available}"

    return path.read_text()


@mcp.tool(
    description=(
        "Return graph statistics for the analysed codebase: "
        "file count, language breakdown, dependency edges, and top hub files."
    )
)
def la_graph_stats(directory: str) -> str:
    """Args:
    directory: Absolute path to the initialised project root.
    """
    graph = _load_graph(directory)
    if graph is None:
        return json.dumps({"error": "No graph found. Run la_analyze first."})
    try:
        stats = graph.stats()
        hubs = [{"file": p, "imported_by": n} for p, n in graph.hub_files(top_n=5)]
        return json.dumps({"stats": stats, "top_hubs": hubs}, indent=2)
    finally:
        graph.close()


@mcp.tool(
    description=(
        "Query the dependency graph for a specific file. "
        "Find what a file imports and what files import it."
    )
)
def la_graph_query(
    directory: str,
    relative_path: str,
    direction: str = "both",
) -> str:
    """Args:
    directory:     Absolute path to the initialised project root.
    relative_path: File path as shown in la_status (e.g. 'src/models.py').
    direction:     'imports' | 'used_by' | 'both' (default).
    """
    graph = _load_graph(directory)
    if graph is None:
        return json.dumps({"error": "No graph found. Run la_analyze first."})
    try:
        result: dict[str, Any] = {"file": relative_path}
        if direction in ("imports", "both"):
            result["imports"] = graph.dependencies_of(relative_path)
        if direction in ("used_by", "both"):
            result["used_by"] = graph.dependents_of(relative_path)
        return json.dumps(result, indent=2)
    finally:
        graph.close()


@mcp.tool(
    description=(
        "Full-text search over module summaries using FTS5. "
        "Find all modules related to a concept like 'payment', 'auth', or 'queue'."
    )
)
def la_search(directory: str, query: str, limit: int = 20) -> str:
    """Args:
    directory: Absolute path to the initialised project root.
    query:     FTS5 search query (e.g. 'payment', 'auth OR login').
    limit:     Maximum results to return (default 20).
    """
    state = _load_state(directory)
    if state is None:
        return json.dumps({"error": "No pipeline state found. Run la_analyze first."})
    results = state.search_summaries(query, limit=limit)
    return json.dumps(
        {"query": query, "count": len(results), "results": results}, indent=2
    )


@mcp.tool(
    description=(
        "Store a cross-session agent memory entry. "
        "Use this to persist facts, decisions, or notes across pipeline runs."
    )
)
def la_memory_set(directory: str, key: str, value: str, agent: str = "") -> str:
    """Args:
    directory: Absolute path to the initialised project root.
    key:       Memory key (unique identifier).
    value:     Value to store (any string or JSON).
    agent:     Optional agent name for attribution.
    """
    state = _load_state(directory)
    if state is None:
        return "Error: No pipeline state found. Run la_analyze first."
    state.memory_set(key, value, agent=agent)
    return f"Memory stored: {key}"


@mcp.tool(description="Retrieve a cross-session agent memory entry by key.")
def la_memory_get(directory: str, key: str) -> str:
    """Args:
    directory: Absolute path to the initialised project root.
    key:       Memory key to retrieve.
    """
    state = _load_state(directory)
    if state is None:
        return "Error: No pipeline state found."
    value = state.memory_get(key)
    return json.dumps({"key": key, "value": value}, indent=2)


@mcp.tool(
    description=(
        "Run a read-only Cypher statement against the code knowledge graph. "
        "Use MATCH patterns to explore files, symbols, and import relationships. "
        "Always use $parameters, never string-interpolate values."
    )
)
def la_graph_cypher(
    directory: str,
    statement: str,
    params: str = "{}",
) -> str:
    """Args:
        directory: Absolute path to the initialised project root.
        statement: Cypher read statement (MATCH … RETURN …).
        params:    JSON object of parameters, e.g. '{\"name\": \"models\"}'. Default: '{}'.

    Example statements:
        MATCH (f:File {language: 'python'}) RETURN f.path, f.lines ORDER BY f.lines DESC LIMIT 10
        MATCH (f:File)-[:DEFINES]->(s:Symbol) WHERE s.name =~ '(?i).*auth.*' RETURN f.path, s.name
        MATCH (f:File)<-[:IMPORTS]-(g:File) RETURN f.path, count(g) AS fan_in ORDER BY fan_in DESC LIMIT 5
    """  # noqa: E501
    graph = _load_graph(directory)
    if graph is None:
        return json.dumps({"error": "No graph found. Run la_analyze first."})
    try:
        p = json.loads(params) if params else {}
        rows = graph.cypher(statement, p)
        return json.dumps({"rows": rows, "count": len(rows)}, indent=2)
    except Exception as exc:
        return json.dumps({"error": str(exc)})
    finally:
        graph.close()


@mcp.tool(
    description=(
        "Find all files that define symbols matching a keyword. "
        "Use this to locate the boundary of a feature (e.g. 'payment', 'auth', "
        "'export')."
    )
)
def la_graph_find_feature(directory: str, keyword: str) -> str:
    """Args:
    directory: Absolute path to the initialised project root.
    keyword:   Keyword to search in symbol names (case-insensitive).
    """
    graph = _load_graph(directory)
    if graph is None:
        return json.dumps({"error": "No graph found. Run la_analyze first."})
    try:
        results = graph.files_touching(keyword)
        return json.dumps(
            {"keyword": keyword, "count": len(results), "files": results}, indent=2
        )
    finally:
        graph.close()


@mcp.tool(
    description=(
        "Find the shortest import chain between two files. "
        "Useful for tracing how a change in one module propagates to another."
    )
)
def la_graph_import_chain(directory: str, from_path: str, to_path: str) -> str:
    """Args:
    directory: Absolute path to the initialised project root.
    from_path: Source file relative path (as shown in la_status).
    to_path:   Target file relative path.
    """
    graph = _load_graph(directory)
    if graph is None:
        return json.dumps({"error": "No graph found. Run la_analyze first."})
    try:
        chain = graph.import_chain(from_path, to_path)
        if chain is None:
            return json.dumps(
                {"from": from_path, "to": to_path, "reachable": False, "chain": []}
            )
        return json.dumps(
            {
                "from": from_path,
                "to": to_path,
                "reachable": True,
                "steps": len(chain) - 1,
                "chain": chain,
            },
            indent=2,
        )
    finally:
        graph.close()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def serve() -> None:
    """Start the Legacy Alchemy MCP server over stdio."""
    mcp.run(transport="stdio")


if __name__ == "__main__":
    serve()
