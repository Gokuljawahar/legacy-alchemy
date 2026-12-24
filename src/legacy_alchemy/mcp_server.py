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
  la_spec_next     — modules that still need a spec, dependencies first
  la_spec_context  — graph context + numbered source + template for one module
  la_spec_write    — validate and save a spec written by the calling agent's LLM

Specs are written by the LLM of the agent calling these tools; this server
never calls an LLM. Parsing, the graph and validation are plain Python.

Usage:
  Started automatically by Kiro via .kiro/settings/mcp.json.
  Transport: stdio (default for local MCP servers).
"""

from __future__ import annotations

import contextlib
import json
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from legacy_alchemy import __version__
from legacy_alchemy.agents import spec_writer
from legacy_alchemy.init import LEGACY_DIR, is_initialized, run_init
from legacy_alchemy.scanner import source_lines
from legacy_alchemy.services.query import NoIndex, QueryService, load_query
from legacy_alchemy.services.specs import SpecViews
from legacy_alchemy.store.progress import DB_FILE, MigrationState

mcp = MCPServer(
    name="legacy-alchemy",
    version=__version__,
    instructions=(
        "Legacy Alchemy analyses legacy source code and produces "
        "Language-Agnostic Specs (LAS). "
        "Call la_init to set up a project, then la_analyze to parse the code and "
        "build the graph. You (the calling agent) write the specs: loop over "
        "la_spec_next, la_spec_context for each module, write the spec from that "
        "context, and save it with la_spec_write. Use la_spec_read to inspect output."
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


def _load_graph(directory: str) -> QueryService | None:
    """Reads for the analyzed project, from SQLite; None before `analyze`."""
    try:
        return load_query(_legacy_dir(directory))
    except NoIndex:
        return None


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
        "Parse a source tree and build the code graph (deterministic, no LLM). "
        "Stages: Scan → Graph → Archaeologist → Reconcile existing specs. "
        "Afterwards, write specs with la_spec_next / la_spec_context / la_spec_write."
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

    # stdout is the MCP stdio channel: the pipeline's console output (progress,
    # summary table) goes to stderr, which MCP servers may use for logging.
    with contextlib.redirect_stdout(sys.stderr):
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


@contextlib.contextmanager
def _specs(directory: str) -> Iterator[SpecViews | None]:
    """The project's specs; None before analyze."""
    graph = _load_graph(directory)
    if graph is None:
        yield None
        return
    try:
        yield SpecViews(graph, _legacy_dir(directory))
    finally:
        graph.close()


@mcp.tool(
    description=(
        "Return the spec of every module as JSON: its state (accepted, waiting "
        "for approval, needs a human, stale, missing), rules and review findings."
    )
)
def la_status(directory: str) -> str:
    """Args:
    directory: Absolute path to the initialised project root.
    """
    state = _load_state(directory)
    with _specs(directory) as views:
        if state is None or views is None:
            return json.dumps(
                {"error": "No pipeline state found. Run la_analyze first."}
            )
        modules = [
            {
                "path": s.module_path,
                "language": s.language,
                "state": s.state,
                "rules_count": s.rules,
                "findings": list(s.findings),
                "reason": s.reason,
                "spec_path": s.location,
            }
            for s in views.overview()
        ]
        counts = views.counts()
    return json.dumps(
        {
            "pipeline_status": state.pipeline_status.value,
            "source_root": state.source_root,
            "started_at": state.started_at,
            "completed_at": state.completed_at,
            "progress": state.progress(),
            "counts": counts,
            "modules": modules,
        },
        indent=2,
    )


@mcp.tool(description="List the current spec of every module that has one.")
def la_spec_list(directory: str) -> str:
    """Args:
    directory: Absolute path to the initialised project root.
    """
    with _specs(directory) as views:
        specs = [
            {"module": s.module_path, "state": s.state, "rules": s.rules}
            for s in (views.overview() if views else [])
            if s.spec_id
        ]
    if not specs:
        return json.dumps({"error": "No specs generated yet. Run la_analyze first."})
    return json.dumps({"count": len(specs), "specs": specs}, indent=2)


@mcp.tool(
    description=(
        "Read the current spec of a module as Markdown, with every rule's id, "
        "statement, confidence and path:start-end citations. Get the module "
        "from la_spec_list."
    )
)
def la_spec_read(directory: str, spec_name: str) -> str:
    """Args:
    directory: Absolute path to the initialised project root.
    spec_name: Module path from la_spec_list, or its file name.
    """
    with _specs(directory) as views:
        if views is None:
            return f"Spec '{spec_name}' not found. Available: []"
        module = views.find(spec_name)
        spec = views.current(module) if module else None
        if spec is None:
            available = [s.module_path for s in views.overview() if s.spec_id]
            return f"Spec '{spec_name}' not found. Available: {available}"
        return str(views.render(spec))


@mcp.tool(
    description=(
        "List modules that still need a spec (never written, or source changed since), "
        "ordered so dependencies come first. Work through them with la_spec_context "
        "and la_spec_write."
    )
)
def la_spec_next(directory: str, limit: int = 10) -> str:
    """Args:
    directory: Absolute path to the initialised project root.
    limit:     Maximum modules to return (default 10).
    """
    state = _load_state(directory)
    graph = _load_graph(directory)
    if state is None or graph is None:
        return json.dumps({"error": "No analysis found. Run la_analyze first."})
    try:
        todo = spec_writer.pending_modules(graph, state, _legacy_dir(directory))
        return json.dumps(
            {
                "remaining": len(todo),
                "next": todo[: max(limit, 1)],
                "progress": state.progress(),
            },
            indent=2,
        )
    finally:
        graph.close()


@mcp.tool(
    description=(
        "Get everything needed to write the spec for one module: symbols with line "
        "ranges, calls and callers, imports and dependents, specs of its dependencies, "
        "line-numbered source, the spec template and writing rules. Write the spec "
        "yourself from this context, then save it with la_spec_write."
    )
)
def la_spec_context(directory: str, relative_path: str) -> str:
    """Args:
    directory:     Absolute path to the initialised project root.
    relative_path: Module path from la_spec_next.
    """
    state = _load_state(directory)
    graph = _load_graph(directory)
    if state is None or graph is None:
        return json.dumps({"error": "No analysis found. Run la_analyze first."})
    try:
        ctx = spec_writer.build_context(
            graph, state, _legacy_dir(directory), relative_path
        )
        return json.dumps(ctx, indent=2)
    except (KeyError, FileNotFoundError) as exc:
        return json.dumps({"error": str(exc)})
    finally:
        graph.close()


@mcp.tool(
    description=(
        "Save a spec you wrote for a module. It is checked first: all template "
        "sections must be present and every business rule must cite real source "
        "lines as (L<n>) or (L<start>-L<end>). On errors nothing is saved; fix them "
        "and call again."
    )
)
def la_spec_write(directory: str, relative_path: str, content: str) -> str:
    """Args:
    directory:     Absolute path to the initialised project root.
    relative_path: Module path the spec describes.
    content:       Full spec Markdown following the template from la_spec_context.
    """
    state = _load_state(directory)
    graph = _load_graph(directory)
    if state is None or graph is None:
        return json.dumps({"error": "No analysis found. Run la_analyze first."})
    try:
        ld = _legacy_dir(directory)
        errors, path = spec_writer.save_spec(graph, state, ld, relative_path, content)
        if errors:
            return json.dumps({"saved": False, "errors": errors}, indent=2)
        remaining = len(spec_writer.pending_modules(graph, state, ld))
        return json.dumps(
            {
                "saved": True,
                "spec": str(path),
                "business_rules": len(spec_writer.business_rules(content)),
                "remaining": remaining,
            },
            indent=2,
        )
    finally:
        graph.close()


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


@mcp.tool(
    description=(
        "Read source code from the analysed codebase, optionally a line range or a "
        "single symbol. Use this to ground every claim in actual code. "
        "Pass `symbol` (a qualname from la_graph_symbols) to read exactly that "
        "function/class."
    )
)
def la_read_source(
    directory: str,
    relative_path: str,
    start_line: int = 0,
    end_line: int = 0,
    symbol: str = "",
) -> str:
    """Args:
    directory:     Absolute path to the initialised project root.
    relative_path: File path as shown in la_status.
    start_line:    First line to return (1-based). 0 = from the start.
    end_line:      Last line to return (inclusive). 0 = to the end.
    symbol:        Qualified symbol name, e.g. 'Pipeline.run'. Overrides the line range.
    """
    state = _load_state(directory)
    if state is None or not state.source_root:
        return json.dumps({"error": "No pipeline state found. Run la_analyze first."})

    root = spec_writer.source_root(state, Path(directory).resolve())
    target = (root / relative_path).resolve()
    if not target.is_relative_to(root):
        return json.dumps({"error": "Path escapes the source root."})
    if not target.is_file():
        return json.dumps({"error": f"File not found: {relative_path}"})

    if symbol:
        graph = _load_graph(directory)
        if graph is None:
            return json.dumps({"error": "No graph found. Run la_analyze first."})
        try:
            match = next(
                (
                    s
                    for s in graph.symbol_details(relative_path)
                    if s["qualname"] == symbol
                ),
                None,
            )
        finally:
            graph.close()
        if match is None:
            return json.dumps(
                {"error": f"Symbol '{symbol}' not found in {relative_path}."}
            )
        start_line, end_line = match["start_line"], match["end_line"]

    lines = source_lines(target)
    first = max(start_line, 1)
    last = min(end_line, len(lines)) if end_line > 0 else len(lines)
    body = "\n".join(f"{n:>5}  {lines[n - 1]}" for n in range(first, last + 1))
    return json.dumps(
        {
            "file": relative_path,
            "start_line": first,
            "end_line": last,
            "total_lines": len(lines),
            "source": body,
        },
        indent=2,
    )


@mcp.tool(
    description=(
        "List the symbols (functions, classes, methods) a file defines, with line "
        "ranges, "
        "plus what each calls and what calls it. Resolved statically, so calls through "
        "untyped variables are not included."
    )
)
def la_graph_symbols(
    directory: str, relative_path: str, include_calls: bool = True
) -> str:
    """Args:
    directory:     Absolute path to the initialised project root.
    relative_path: File path as shown in la_status.
    include_calls: Include callees/callers for each symbol (default True).
    """
    graph = _load_graph(directory)
    if graph is None:
        return json.dumps({"error": "No graph found. Run la_analyze first."})
    try:
        symbols = graph.symbol_details(relative_path)
        if include_calls:
            for s in symbols:
                s["calls"] = graph.callees_of(relative_path, s["qualname"])
                s["called_by"] = graph.callers_of(relative_path, s["qualname"])
        meta = graph.file_meta(relative_path)
        return json.dumps(
            {
                "file": relative_path,
                "parse_error": meta["parse_error"] if meta else "",
                "external_imports": meta["external_imports"] if meta else [],
                "module_level_calls": graph.callees_of(relative_path),
                "symbols": symbols,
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
