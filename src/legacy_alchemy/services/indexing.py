"""Index a source tree into the canonical Relate graph.

    with open_store(legacy_dir / "state.db") as state:
        report = index_project(state, source_root)

SQLite keeps project and workflow history. Parsed files, units, relationships,
data stores, dependencies, diagnostics and the incremental parse cache live in
``code.rl`` beside it.

A file is parsed only when its hash or parser version differs from the cached
Relate record. Resolution still covers the whole project because one changed
file can change targets in unchanged files.

The complete next graph is committed to a temporary Relate file and atomically
renamed. A crash leaves either the previous complete graph or the next one.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from legacy_alchemy.core.model import Diagnostic, ParsedFile, ParsedProject
from legacy_alchemy.cypher import relate_graph
from legacy_alchemy.cypher.models import (
    DataStoreRef,
    DependencyInput,
    EdgeInput,
    EntityInput,
    FileInput,
)
from legacy_alchemy.graph.resolver import ResolvedProject, resolve
from legacy_alchemy.parsers.lookup import parse_bytes
from legacy_alchemy.parsers.project import iter_source_files, not_legacy_files
from legacy_alchemy.parsers.registry import ParserRegistry, default_registry
from legacy_alchemy.store import Store

#: Stages reported to `on_stage`, in order. Tests stop the process at each.
STAGES = ("parsed", "resolved", "written", "committed")


@dataclass(frozen=True)
class IndexReport:
    project_id: int
    parsed: tuple[str, ...]  # files parsed in this run
    reused: tuple[str, ...]  # unchanged files whose cached facts were used
    removed: tuple[str, ...]  # files that no longer exist
    entities: int
    edges: int
    #: files not indexed because their language is not a legacy language,
    #: `relative_path -> language name` ("Python")
    not_legacy: dict[str, str] = field(default_factory=dict)

    @property
    def files(self) -> int:
        return len(self.parsed) + len(self.reused)


def index_project(
    store: Store,
    root: Path,
    *,
    project_root: Path | None = None,
    name: str | None = None,
    registry: ParserRegistry | None = None,
    on_stage: Callable[[str], None] | None = None,
    force: bool = False,
) -> IndexReport:
    """Index the source tree *root* into *store* and commit.

    The project is identified by *project_root* (the folder holding
    `.legacy-alchemy/`), or by *root* when it is not given. Paths in the index
    are relative to *root*. With *force* every file is parsed again.
    """
    reg = registry or default_registry()
    root = root.resolve()
    owner = (project_root or root).resolve()
    stage = on_stage or (lambda _s: None)
    project = store.projects.ensure(name or owner.name, str(owner), str(root))
    # Project identity and workflow state live in SQLite. Commit that small piece
    # before building the independently atomic Relate graph.
    store.commit()
    graph_path = relate_graph.graph_path(store.database_path)
    with relate_graph.write_lock(graph_path):
        return _index_graph(project.id, root, reg, graph_path, stage, force)


def _index_graph(
    project_id: int,
    root: Path,
    registry: ParserRegistry,
    graph_path: Path,
    stage: Callable[[str], None],
    force: bool,
) -> IndexReport:
    """Build one graph generation while holding its single-writer lock."""
    cache = {} if force else relate_graph.cached_facts(graph_path)
    previous_snapshot = (
        relate_graph.load(graph_path)
        if relate_graph.generation_of(graph_path) is not None
        else None
    )
    previous = previous_snapshot.files if previous_snapshot is not None else ()

    files: list[ParsedFile] = []
    sizes: dict[str, int] = {}
    cacheable: set[str] = set()
    parsed: list[str] = []
    reused: list[str] = []
    for path, relative_path, language in iter_source_files(root, registry):
        raw = path.read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        sizes[relative_path] = len(raw)
        parser = registry.get_parser_for(relative_path)
        version = parser.version if parser is not None else None
        hit = cache.get(relative_path)
        if hit is not None and hit.sha256 == sha and hit.parser_version == version:
            files.append(ParsedFile.from_dict(hit.facts))
            reused.append(relative_path)
            cacheable.add(relative_path)
            continue
        result = parse_bytes(relative_path, raw, registry)
        if result is None:  # no parser: listed, hashed, nothing else
            result = ParsedFile(
                path=relative_path,
                language=language,
                lines=raw.decode("utf-8", errors="replace").count("\n") + 1,
                sha256=sha,
            )
        files.append(result)
        parsed.append(relative_path)
        if getattr(parser, "available", True):
            cacheable.add(relative_path)
    stage("parsed")
    on_disk = {file.path for file in files}
    removed = sorted(file.path for file in previous if file.path not in on_disk)
    if not parsed and not removed and previous_snapshot is not None:
        # Resolution and persistence are deterministic functions of the unchanged
        # cached facts, so keep the same immutable generation.
        stage("resolved")
        stage("written")
        stage("committed")
        return IndexReport(
            project_id=project_id,
            parsed=(),
            reused=tuple(reused),
            removed=(),
            entities=len(previous_snapshot.entities),
            edges=len(previous_snapshot.edges),
            not_legacy=not_legacy_files(root),
        )

    resolved = resolve(
        ParsedProject(root=str(root), files=tuple(files)), registry.resolvers()
    )
    stage("resolved")

    prepared = relate_graph.prepare(
        graph_path,
        project_id,
        _graph_data(files, resolved, registry, sizes, cacheable),
    )
    try:
        stage("written")
        prepared.install()
    except BaseException:
        prepared.discard()
        raise
    stage("committed")

    return IndexReport(
        project_id=project_id,
        parsed=tuple(parsed),
        reused=tuple(reused),
        removed=tuple(removed),
        entities=len(resolved.nodes),
        edges=len(resolved.edges) + len(resolved.accesses),
        not_legacy=not_legacy_files(root),
    )


_LINE_SPAN = re.compile(r"lines? (\d+)(?:-(\d+))?")


def parse_problem(diagnostics: Sequence[Diagnostic]) -> str:
    """Why a file's symbols may be incomplete, or "" when it parsed cleanly.

    - A parser that could not run (grammar not built, query broken):
      "not parsed: <reason>". These diagnostics have no line.
    - Tree-sitter syntax errors: "parse errors on N line(s)", N being the
      lines the errors span, added up.
    """
    errors = [x for x in diagnostics if x.severity == "error"]
    if not errors:
        return ""
    first = errors[0]
    if first.line is None:
        return f"not parsed: {first.message}"
    lines = 0
    for x in errors:
        span = _LINE_SPAN.search(x.message)
        if span:
            start = int(span.group(1))
            lines += int(span.group(2) or start) - start + 1
        elif x.line is not None:
            lines += 1
    return f"parse errors on {lines} line(s)"


def _graph_data(
    files: list[ParsedFile],
    resolved: ResolvedProject,
    registry: ParserRegistry,
    sizes: dict[str, int],
    cacheable: set[str],
) -> relate_graph.GraphData:
    """Convert parser and resolver output to the canonical Relate records."""
    status = {n.path: n.parse_status for n in resolved.nodes if n.kind == "module"}
    entities: list[tuple[str, EntityInput]] = []
    for node in resolved.nodes:
        entity = node.entity
        entities.append(
            (
                node.path,
                EntityInput(
                    node.node_id,
                    entity.kind,
                    entity.name,
                    entity.qualified_name,
                    entity.span.start_line,
                    entity.span.end_line,
                    node.parent_id,
                    entity.signature,
                    entity.docstring,
                    entity.decorators,
                    entity.spelling,
                ),
            )
        )

    graph_files = []
    for file in files:
        parser = registry.get_parser_for(file.path)
        graph_files.append(
            FileInput(
                file.path,
                file.language,
                file.sha256,
                file.lines,
                sizes.get(file.path, 0),
                parser=type(parser).__name__ if parser is not None else None,
                parser_version=parser.version if parser is not None else None,
                parse_status=status.get(file.path, "unparsed"),
                diagnostics=tuple(d.to_dict() for d in file.diagnostics),
                facts=file.to_dict() if file.path in cacheable else None,
            )
        )

    edges = [
        EdgeInput(
            edge.kind,
            edge.src_id,
            edge.dst_id,
            edge.dst_ref,
            edge.line,
            edge.resolution,
            edge.reason,
            edge.candidates,
        )
        for edge in resolved.edges
    ]
    for access in resolved.accesses:
        edges.append(
            EdgeInput(
                "ACCESSES",
                access.src_id,
                None,
                access.dst_ref,
                access.line,
                access.resolution,
                access.reason,
                access.candidates,
                dst_store=(
                    DataStoreRef(
                        access.store.kind,
                        access.store.name,
                        access.store.qualifier,
                    )
                    if access.store is not None
                    else None
                ),
                op=access.op,
            )
        )
    dependencies = tuple(
        DependencyInput(
            dep.source_file,
            dep.target,
            dep.kind,
            dep.target_path,
            dep.line,
            dep.resolution,
        )
        for dep in resolved.dependencies
    )
    return relate_graph.GraphData(
        tuple(graph_files),
        tuple(entities),
        tuple(edges),
        dependencies,
        {file.path: parse_problem(file.diagnostics) for file in files},
    )
