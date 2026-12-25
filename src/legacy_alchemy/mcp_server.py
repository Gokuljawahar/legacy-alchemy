"""Legacy Alchemy MCP server.

Exposes the index and the specs as MCP tools so a coding agent can call them
from chat without leaving the IDE.

Tools exposed:
  la_init          — initialise a legacy-alchemy project in a directory
  la_analyze       — index a source tree into the code graph
  la_status        — the state of every module's spec, as JSON
  la_spec_list     — the current spec of every module that has one
  la_spec_read     — one spec as Markdown
  la_gaps          — the code that no rule of a spec cites
  la_spec_next     — modules that still need a spec, dependencies first
  la_spec_context  — the Analyst input for one module, as a run gives it
  la_spec_write    — validate and save a spec written by the calling agent
  la_graph_*       — reads of the code graph
  la_search        — unit names, spec purposes and rule statements
  la_memory_*      — notes the agent keeps across sessions

Specs are written by the model of the agent calling these tools; this server
never calls a model. Parsing, the graph and validation are plain Python.

Usage:
  Started automatically by Kiro via .kiro/settings/mcp.json.
  Transport: stdio (default for local MCP servers).
"""

from __future__ import annotations

import contextlib
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from legacy_alchemy import __version__
from legacy_alchemy.contracts.specs import (
    AnalystContent,
    AnalystInput,
    ContractError,
    validate_spec,
)
from legacy_alchemy.init import LEGACY_DIR, is_initialized, run_init
from legacy_alchemy.scanner import source_lines
from legacy_alchemy.services.coverage import citations_of, coverage, uncited
from legacy_alchemy.services.indexing import index_project
from legacy_alchemy.services.query import STATE_DB, NoIndex, QueryService, load_query
from legacy_alchemy.services.specs import SpecViews
from legacy_alchemy.store import open_store
from legacy_alchemy.store.checkpoints import latest_modules
from legacy_alchemy.workflow.lock import RunLocked, project_lock
from legacy_alchemy.workflow.stages.specs import HOST_AGENT, save_spec, start_host_run

mcp = MCPServer(
    name="legacy-alchemy",
    version=__version__,
    instructions=(
        "Legacy Alchemy analyses legacy source code and produces "
        "Language-Agnostic Specs (LAS). "
        "Call la_init to set up a project, then la_analyze to parse the code and "
        "build the graph. You (the calling agent) may write specs: loop over "
        "la_spec_next, la_spec_context for each module, write the spec as JSON "
        "from that input, and save it with la_spec_write. A saved spec is a "
        "draft; `legacy-alchemy run` has it reviewed. Use la_spec_read to read "
        "specs."
    ),
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _legacy_dir(directory: str) -> Path:
    return Path(directory).resolve() / LEGACY_DIR


def _load_graph(directory: str) -> QueryService | None:
    """Reads for the analyzed project, from SQLite; None before `analyze`."""
    try:
        return load_query(_legacy_dir(directory))
    except NoIndex:
        return None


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


def _busy(legacy_dir: Path) -> set[str]:
    """Modules a `run` that is working now has still to do."""
    try:
        with project_lock(legacy_dir):
            return set()
    except RunLocked:
        return {
            m
            for m, p in latest_modules(legacy_dir).items()
            if p.get("status") in ("todo", "review")
        }


#: states of a module that still needs a spec from someone
_TO_WRITE = ("missing", "stale", "rejected", "needs a human", "waiting")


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
        "Parse a source tree into the code graph (deterministic, no model). "
        "Unchanged files are not parsed again. Afterwards, write specs with "
        "la_spec_next / la_spec_context / la_spec_write."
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
    force:     Parse every file again.
    """
    cwd = Path(directory).resolve()
    if not is_initialized(cwd):
        return f"Error: {directory} is not initialised. Run la_init first."

    legacy_dir = cwd / LEGACY_DIR
    # A relative `source` is relative to the project directory, not to the
    # server process's working directory. An absolute `source` is used as is.
    source_root = (cwd / source).resolve() if source else cwd
    with open_store(legacy_dir / STATE_DB) as store:
        report = index_project(store, source_root, project_root=cwd, force=force)
    graph = load_query(legacy_dir)
    try:
        stats = graph.stats()
        partial = graph.partial_files()
    finally:
        graph.close()
    return json.dumps(
        {
            "source_root": str(source_root),
            "files": stats["files"],
            "languages": stats["languages"],
            "parsed": len(report.parsed),
            "unchanged": len(report.reused),
            "removed": len(report.removed),
            "units": stats["symbols"],
            "calls_connected": stats["calls_resolved"],
            "calls_not_connected": stats["calls_seen"] - stats["calls_resolved"],
            # their units are unknown, not absent
            "not_fully_parsed": partial,
            # not indexed: Python and other languages that are not legacy
            "not_a_legacy_language": sorted(report.not_legacy),
        },
        indent=2,
    )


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
    with _specs(directory) as views:
        if views is None:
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
        root = str(views.graph.source_root)
    return json.dumps(
        {"source_root": root, "counts": counts, "modules": modules}, indent=2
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
        "What did the specs miss? Per module the parts (paragraphs, functions, "
        "events, steps) that no business rule cites, known writers of data first. "
        "Computed from the graph, no model. A part may need no rule, such as "
        "opening a file: read it and decide. State 'no spec' or 'outdated': not "
        "checked. 'unknown': nothing in the file was recognised as code, read it "
        "yourself. 'unread': why a file was not read completely."
    )
)
def la_gaps(directory: str, relative_path: str = "") -> str:
    """Args:
    directory:     Absolute path to the initialised project root.
    relative_path: Only this module. Empty: all modules.
    """
    with _specs(directory) as views:
        found = coverage(views) if views else []
    found = [c for c in found if relative_path in ("", c.module_path)]
    if not found:
        return json.dumps({"error": "No such module. Run la_analyze first."})
    return json.dumps(
        [
            {
                "module": c.module_path,
                "state": c.state,
                "parts": c.parts,
                "not_cited": [p.to_dict() for p in c.uncited],
                "unread": c.unread,
            }
            for c in found
        ],
        indent=2,
    )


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
        "List modules that still need a spec (none yet, stale, rejected, or "
        "needing a human), dependencies first. A module a running "
        "`legacy-alchemy run` works on is left out. Work through them with "
        "la_spec_context and la_spec_write."
    )
)
def la_spec_next(directory: str, limit: int = 10) -> str:
    """Args:
    directory: Absolute path to the initialised project root.
    limit:     Maximum modules to return (default 10).
    """
    with _specs(directory) as views:
        if views is None:
            return json.dumps({"error": "No analysis found. Run la_analyze first."})
        busy = _busy(views.legacy_dir)
        todo = [
            s.module_path
            for s in views.overview()
            if s.state in _TO_WRITE and s.module_path not in busy
        ]
        todo = views.graph.dependency_order(todo)
        counts = views.counts()
    return json.dumps(
        {"remaining": len(todo), "next": todo[: max(limit, 1)], "counts": counts},
        indent=2,
    )


@mcp.tool(
    description=(
        "Get the input for writing one module's spec, the same one `legacy-alchemy "
        "run` gives its Analyst: the files you may cite with their hashes and "
        "line counts, units with line ranges, calls and callers, dependencies, "
        "the specs of its dependencies and line-numbered source. Write the spec "
        "as JSON matching `output_schema`, then save it with la_spec_write."
    )
)
def la_spec_context(directory: str, relative_path: str) -> str:
    """Args:
    directory:     Absolute path to the initialised project root.
    relative_path: Module path from la_spec_next.
    """
    with _specs(directory) as views:
        if views is None:
            return json.dumps({"error": "No analysis found. Run la_analyze first."})
        store = views.graph.store
        try:
            store.begin_write()
            given = start_host_run(views.graph, store, relative_path)
            store.commit()
        except (KeyError, FileNotFoundError) as exc:
            store.rollback()
            return json.dumps({"error": str(exc).strip("'\"")})
    return json.dumps(
        {
            "input": given.model_dump(mode="json"),
            "output_schema": AnalystContent.model_json_schema(),
        },
        indent=2,
    )


@mcp.tool(
    description=(
        "Save the spec you wrote for a module, as JSON matching the "
        "`output_schema` of la_spec_context. It is checked against that input "
        "first: every rule cites lines of a file it was given. On errors nothing "
        "is saved and each error names its field; fix them and call again. A "
        "saved spec is a draft until `legacy-alchemy run` has it reviewed."
    )
)
def la_spec_write(directory: str, relative_path: str, content: str) -> str:
    """Args:
    directory:     Absolute path to the initialised project root.
    relative_path: Module path the spec describes.
    content:       The spec as JSON (AnalystContent).
    """
    with _specs(directory) as views:
        if views is None:
            return json.dumps({"error": "No analysis found. Run la_analyze first."})
        graph, store = views.graph, views.graph.store
        runs = [
            r
            for r in store.runs.for_project(
                graph.project_id, agent=HOST_AGENT, status="started"
            )
            if isinstance(r.input, dict) and r.input.get("module_path") == relative_path
        ]
        if not runs:
            return json.dumps(
                {"error": f"Call la_spec_context for {relative_path} first."}
            )
        run = runs[-1]
        given = AnalystInput.model_validate({**run.input, "run_id": run.id})
        try:
            spec = validate_spec(content, given)
        except ContractError as exc:
            return json.dumps({"saved": False, "errors": list(exc.errors)}, indent=2)
        store.begin_write()
        outcome = save_spec(store, run, graph.source_root, relative_path, spec, given)
        if outcome["outcome"] != "saved":
            return json.dumps(
                {
                    "saved": False,
                    "errors": outcome["errors"]
                    + ["Call la_spec_context again for a new input."],
                },
                indent=2,
            )
        remaining = sum(1 for s in views.overview() if s.state in _TO_WRITE)
        body = spec.model_dump(mode="json")
        _parts, missed = uncited(graph, relative_path, citations_of(body))
    return json.dumps(
        {
            "saved": True,
            "spec_id": outcome["spec_id"],
            "rules": len(spec.rules),
            "not_cited": [p.to_dict() for p in missed],
            "remaining": remaining,
        },
        indent=2,
    )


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
        "Find the files a file calls or includes, and the files that call or "
        "include it."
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
    direction:     'imports' (what it depends on) | 'used_by' | 'both' (default).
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
        "Search unit names, spec purposes and rule statements for plain text "
        "(case does not matter), e.g. 'payment' or 'CALC-INTEREST'."
    )
)
def la_search(directory: str, query: str, limit: int = 20) -> str:
    """Args:
    directory: Absolute path to the initialised project root.
    query:     Text to find.
    limit:     Maximum results to return (default 20).
    """
    with _specs(directory) as views:
        if views is None:
            return json.dumps(
                {"error": "No pipeline state found. Run la_analyze first."}
            )
        results = views.search(query, limit)
    return json.dumps(
        {"query": query, "count": len(results), "results": results}, indent=2
    )


@mcp.tool(
    description=(
        "Store a cross-session agent memory entry. "
        "Use this to persist facts, decisions, or notes across sessions."
    )
)
def la_memory_set(directory: str, key: str, value: str, agent: str = "") -> str:
    """Args:
    directory: Absolute path to the initialised project root.
    key:       Memory key (unique identifier).
    value:     Value to store (any string or JSON).
    agent:     Optional agent name for attribution.
    """
    db = _legacy_dir(directory) / STATE_DB
    if not db.exists():
        return "Error: No pipeline state found. Run la_analyze first."
    with open_store(db, backup=False) as store:
        store.memory.set(key, value, agent=agent)
        store.commit()
    return f"Memory stored: {key}"


@mcp.tool(description="Retrieve a cross-session agent memory entry by key.")
def la_memory_get(directory: str, key: str) -> str:
    """Args:
    directory: Absolute path to the initialised project root.
    key:       Memory key to retrieve.
    """
    db = _legacy_dir(directory) / STATE_DB
    if not db.exists():
        return "Error: No pipeline state found."
    with open_store(db, backup=False) as store:
        value = store.memory.get(key)
    return json.dumps({"key": key, "value": value}, indent=2)


@mcp.tool(
    description=(
        "Run a read-only Cypher statement against the code knowledge graph. "
        "Use MATCH patterns to explore files, symbols, includes and calls. "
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
        MATCH (f:File {language: 'cobol'}) RETURN f.path, f.lines ORDER BY f.lines DESC LIMIT 10
        MATCH (f:File)-[:DEFINES]->(s:Symbol) WHERE s.name =~ '(?i).*auth.*' RETURN f.path, s.name
        MATCH (f:File)<-[:INCLUDES]-(g:File) RETURN f.path, count(g) AS fan_in ORDER BY fan_in DESC LIMIT 5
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
    graph = _load_graph(directory)
    if graph is None:
        return json.dumps({"error": "No pipeline state found. Run la_analyze first."})
    root = graph.source_root.resolve()
    target = (root / relative_path).resolve()
    try:
        if not target.is_relative_to(root):
            return json.dumps({"error": "Path escapes the source root."})
        if not target.is_file():
            return json.dumps({"error": f"File not found: {relative_path}"})
        details = graph.symbol_details(relative_path) if symbol else []
    finally:
        graph.close()
    if symbol:
        match = next((s for s in details if s["qualname"] == symbol), None)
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
