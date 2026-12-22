"""Index a source tree into the store: scan, parse, resolve, persist.

    with open_store(legacy_dir / "state.db") as store:
        report = index_project(store, source_root)

R2.5: a file is parsed only when its hash or its parser's version differs from
the cached run. Its facts are kept in `source_files.facts_json`; resolution
always covers the whole project, because a change in one file can change the
targets of edges in others.

R2.6: everything is written in one transaction and committed at the end. If the
process dies before the commit, SQLite rolls back and the store holds the old
index; after it, the new one. There is no state in between.

A parser that cannot run (its grammar is not built) still yields a file with a
diagnostic, but that result is not cached: it is parsed again once the grammar
is there, even if the file is unchanged.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from legacy_alchemy.core.model import ParsedFile, ParsedProject
from legacy_alchemy.graph.resolver import ResolvedProject, resolve
from legacy_alchemy.parsers.lookup import parse_bytes
from legacy_alchemy.parsers.project import iter_source_files
from legacy_alchemy.parsers.registry import ParserRegistry, default_registry
from legacy_alchemy.store import Store
from legacy_alchemy.store.models import (
    DataStoreRef,
    DependencyInput,
    EdgeInput,
    EntityInput,
    FileInput,
)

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
) -> IndexReport:
    """Index the source tree *root* into *store* and commit.

    The project is identified by *project_root* (the folder holding
    `.legacy-alchemy/`), or by *root* when it is not given. Paths in the index
    are relative to *root*.
    """
    reg = registry or default_registry()
    root = root.resolve()
    owner = (project_root or root).resolve()
    stage = on_stage or (lambda _s: None)
    project = store.projects.ensure(name or owner.name, str(owner), str(root))
    cache = store.files.cached_facts(project.id)

    files: list[ParsedFile] = []
    sizes: dict[str, int] = {}
    cacheable: set[str] = set()
    parsed: list[str] = []
    reused: list[str] = []
    for path, rel, language in iter_source_files(root, reg):
        raw = path.read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        sizes[rel] = len(raw)
        parser = reg.get_parser_for(rel)
        version = parser.version if parser is not None else None
        hit = cache.get(rel)
        if hit is not None and hit.sha256 == sha and hit.parser_version == version:
            files.append(ParsedFile.from_dict(hit.facts))
            reused.append(rel)
            cacheable.add(rel)
            continue
        result = parse_bytes(rel, raw, reg)
        if result is None:  # no parser: listed, hashed, nothing else
            result = ParsedFile(
                path=rel,
                language=language,
                lines=raw.decode("utf-8", errors="replace").count("\n") + 1,
                sha256=sha,
            )
        files.append(result)
        parsed.append(rel)
        if getattr(parser, "available", True):
            cacheable.add(rel)
    stage("parsed")

    resolved = resolve(ParsedProject(root=str(root), files=tuple(files)))
    stage("resolved")

    on_disk = {f.path for f in files}
    removed = sorted(
        f.path for f in store.files.for_project(project.id) if f.path not in on_disk
    )
    with store.transaction():
        for gone in removed:
            store.files.delete(project.id, gone)
        _write(store, project.id, files, resolved, reg, sizes, cacheable)
        store.graph_state.bump(project.id)
    stage("written")
    store.commit()
    stage("committed")

    return IndexReport(
        project_id=project.id,
        parsed=tuple(parsed),
        reused=tuple(reused),
        removed=tuple(removed),
        entities=len(resolved.nodes),
        edges=len(resolved.edges) + len(resolved.accesses),
    )


def _write(
    store: Store,
    project_id: int,
    files: list[ParsedFile],
    resolved: ResolvedProject,
    registry: ParserRegistry,
    sizes: dict[str, int],
    cacheable: set[str],
) -> None:
    status = {n.path: n.parse_status for n in resolved.nodes if n.kind == "module"}
    nodes_by_file: dict[str, list[EntityInput]] = {}
    for n in resolved.nodes:
        e = n.entity
        nodes_by_file.setdefault(n.path, []).append(
            EntityInput(
                n.node_id,
                e.kind,
                e.name,
                e.qualified_name,
                e.span.start_line,
                e.span.end_line,
                n.parent_id,
                e.signature,
                e.docstring,
                e.decorators,
                e.spelling,
            )
        )
    for f in files:
        parser = registry.get_parser_for(f.path)
        saved = store.files.upsert(
            project_id,
            FileInput(
                f.path,
                f.language,
                f.sha256,
                f.lines,
                sizes.get(f.path, 0),
                parser=type(parser).__name__ if parser is not None else None,
                parser_version=parser.version if parser is not None else None,
                parse_status=status.get(f.path, "unparsed"),
                diagnostics=tuple(d.to_dict() for d in f.diagnostics),
                facts=f.to_dict() if f.path in cacheable else None,
            ),
        )
        store.entities.replace_for_file(
            project_id, saved.id, nodes_by_file.get(f.path, [])
        )

    edges = [
        EdgeInput(
            e.kind,
            e.src_id,
            e.dst_id,
            e.dst_ref,
            e.line,
            e.resolution,
            e.reason,
            e.candidates,
        )
        for e in resolved.edges
    ]
    for a in resolved.accesses:
        edges.append(
            EdgeInput(
                "ACCESSES",
                a.src_id,
                None,
                a.dst_ref,
                a.line,
                a.resolution,
                a.reason,
                a.candidates,
                dst_store=(
                    DataStoreRef(a.store.kind, a.store.name, a.store.qualifier)
                    if a.store is not None
                    else None
                ),
                op=a.op,
            )
        )
    store.edges.replace_all(project_id, edges)
    store.dependencies.replace_all(
        project_id,
        [
            DependencyInput(
                d.source_file, d.target, d.kind, d.target_path, d.line, d.resolution
            )
            for d in resolved.dependencies
        ],
    )
