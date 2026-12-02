"""Code knowledge graph — relate (embedded Cypher) backend.

Store file:  .legacy-alchemy/code.rl

Schema
------
Nodes:
  (:File   {path, language, lines, sha256, size_bytes})
  (:Symbol {name, kind})          — functions and classes

Relationships:
  (:File)-[:IMPORTS]->(:File)     — file-level import edge
  (:File)-[:DEFINES]->(:Symbol)   — file exports this symbol

Public API (drop-in replacement for the old NetworkX CodeGraph):
  build(nodes)
  save(legacy_dir)      — no-op; relate writes are immediate
  load(legacy_dir)      — opens the .rl store
  close()
  all_files()
  files_by_language(language)
  dependencies_of(relative_path)
  dependents_of(relative_path)
  hub_files(top_n)
  connected_components()
  stats()

New Cypher-powered query methods (used by agents):
  cypher(statement, params)       — run arbitrary read Cypher
  files_touching(keyword)         — files whose symbols match a keyword
  import_chain(from_path, to_path) — shortest IMPORTS path between two files
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import relate

from legacy_alchemy.resolver import resolve
from legacy_alchemy.scanner import FileNode

GRAPH_FILE = "code.rl"


class CodeGraph:
    """Code knowledge graph backed by relate (embedded Cypher DB)."""

    def __init__(self) -> None:
        self._conn: relate.Connection | None = None
        self._legacy_dir: Path | None = None

    # ------------------------------------------------------------------
    # Connection management
    # ------------------------------------------------------------------

    def _db_path(self, legacy_dir: Path) -> str:
        return str(legacy_dir / GRAPH_FILE)

    def _open(self, legacy_dir: Path, read_only: bool = False) -> None:
        self._legacy_dir = legacy_dir
        path = self._db_path(legacy_dir)
        self._conn = relate.connect(path, read_only=read_only)

    def _c(self) -> relate.Connection:
        if self._conn is None:
            raise RuntimeError("CodeGraph not opened — call load() first")
        return self._conn

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:
                pass
            self._conn = None

    def __del__(self) -> None:
        self.close()

    def __enter__(self) -> CodeGraph:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    # ------------------------------------------------------------------
    # Schema bootstrap (idempotent)
    # ------------------------------------------------------------------

    def _ensure_schema(self) -> None:
        c = self._c()
        # Unique constraints double as indexes in relate
        for stmt in [
            # Older stores keyed Symbol on (name, kind), which merged same-named
            # symbols from different files. Drop it before applying the new key.
            "DROP CONSTRAINT symbol_name_unique IF EXISTS",
            "CREATE CONSTRAINT file_path_unique IF NOT EXISTS FOR (f:File) REQUIRE "
            "f.path IS UNIQUE",
            "CREATE CONSTRAINT symbol_id_unique IF NOT EXISTS FOR (s:Symbol) REQUIRE "
            "s.id IS UNIQUE",
            "CREATE INDEX file_language IF NOT EXISTS FOR (f:File) ON (f.language)",
            "CREATE INDEX symbol_name IF NOT EXISTS FOR (s:Symbol) ON (s.name)",
        ]:
            try:
                c.execute(stmt)
            except Exception:
                pass  # constraint/index may already exist

    # ------------------------------------------------------------------
    # Building
    # ------------------------------------------------------------------

    def build(self, nodes: list[FileNode]) -> None:
        """Populate the graph from scanned FileNodes.

        Parsing and resolution are deterministic (see parsing.py and
        resolver.py). Writes happen in one transaction and are batched.
        """
        c = self._c()
        self._ensure_schema()
        resolution = resolve(nodes)

        c.execute("MATCH (n) DETACH DELETE n")
        c.autocommit = False
        try:
            c.execute(
                """
                UNWIND $rows AS r
                MERGE (f:File {path: r.path})
                SET f.language         = r.language,
                    f.lines            = r.lines,
                    f.sha256           = r.sha256,
                    f.size_bytes       = r.size_bytes,
                    f.imports          = r.imports,
                    f.external_imports = r.external_imports,
                    f.parse_error      = r.parse_error
                """,
                {
                    "rows": [
                        {
                            "path": n.relative_path,
                            "language": n.language,
                            "lines": n.lines,
                            "sha256": n.sha256,
                            "size_bytes": n.size_bytes,
                            "imports": n.imports,
                            "external_imports": resolution.external_imports.get(
                                n.relative_path, []
                            ),
                            "parse_error": n.parsed.error,
                        }
                        for n in nodes
                    ]
                },
            )

            symbol_rows = [
                {
                    "id": f"{n.relative_path}::{s.qualname}",
                    "path": n.relative_path,
                    "name": s.name,
                    "qualname": s.qualname,
                    "kind": s.kind,
                    "start_line": s.start_line,
                    "end_line": s.end_line,
                }
                for n in nodes
                for s in n.parsed.symbols
            ]
            if symbol_rows:
                c.execute(
                    """
                    UNWIND $rows AS r
                    MERGE (s:Symbol {id: r.id})
                    SET s.path = r.path, s.name = r.name, s.qualname = r.qualname,
                        s.kind = r.kind, s.start_line = r.start_line, s.end_line = r.end_line
                    WITH s, r
                    MATCH (f:File {path: r.path})
                    MERGE (f)-[:DEFINES]->(s)
                    """,  # noqa: E501
                    {"rows": symbol_rows},
                )

            if resolution.import_edges:
                c.execute(
                    """
                    UNWIND $rows AS r
                    MATCH (a:File {path: r.src}), (b:File {path: r.dst})
                    MERGE (a)-[:IMPORTS]->(b)
                    """,
                    {
                        "rows": [
                            {"src": a, "dst": b}
                            for a, b in sorted(resolution.import_edges)
                        ]
                    },
                )

            symbol_calls: list[dict[str, Any]] = []
            module_calls: list[dict[str, Any]] = []
            for (
                (src_path, src_qual),
                (dst_path, dst_qual),
            ), lines in resolution.call_edges.items():
                row = {
                    "src_path": src_path,
                    "src_id": f"{src_path}::{src_qual}",
                    "dst_id": f"{dst_path}::{dst_qual}",
                    "lines": sorted(set(lines)),
                    "count": len(lines),
                }
                (module_calls if src_qual is None else symbol_calls).append(row)
            if symbol_calls:
                c.execute(
                    """
                    UNWIND $rows AS r
                    MATCH (a:Symbol {id: r.src_id}), (b:Symbol {id: r.dst_id})
                    MERGE (a)-[e:CALLS]->(b)
                    SET e.lines = r.lines, e.count = r.count
                    """,
                    {"rows": symbol_calls},
                )
            if module_calls:  # top-level code (scripts, entry points) calling a symbol
                c.execute(
                    """
                    UNWIND $rows AS r
                    MATCH (a:File {path: r.src_path}), (b:Symbol {id: r.dst_id})
                    MERGE (a)-[e:CALLS]->(b)
                    SET e.lines = r.lines, e.count = r.count
                    """,
                    {"rows": module_calls},
                )

            c.execute(
                "MERGE (m:Meta {key: 'resolution'}) "
                "SET m.calls_total = $total, m.calls_resolved = $resolved",
                {
                    "total": resolution.calls_total,
                    "resolved": resolution.calls_resolved,
                },
            )
            c.commit()
        except Exception:
            c.rollback()
            raise
        finally:
            c.autocommit = True

    # ------------------------------------------------------------------
    # Persistence  (relate writes are immediate; save() is a no-op)
    # ------------------------------------------------------------------

    def save(self, legacy_dir: Path) -> None:
        """No-op — relate writes are immediate and durable."""
        pass

    def load(self, legacy_dir: Path) -> bool:
        """Open the .rl store, creating it if absent. Returns True if it existed."""
        existed = (legacy_dir / GRAPH_FILE).exists()
        self._open(legacy_dir, read_only=False)
        return existed

    def load_readonly(self, legacy_dir: Path) -> bool:
        """Open the .rl store read-only for agent queries."""
        existed = (legacy_dir / GRAPH_FILE).exists()
        if not existed:
            return False
        self._open(legacy_dir, read_only=True)
        return True

    # ------------------------------------------------------------------
    # Core queries  (same names as old NetworkX API)
    # ------------------------------------------------------------------

    def all_files(self) -> list[dict[str, Any]]:
        """Every file with its symbol qualnames and raw imports (3 queries total)."""
        c = self._c()
        symbols: dict[str, list[str]] = {}
        for row in c.execute(
            "MATCH (f:File)-[:DEFINES]->(s:Symbol) "
            "RETURN f.path AS path, s.qualname AS q ORDER BY s.start_line"
        ):
            symbols.setdefault(row["path"], []).append(row["q"])

        rows = c.execute(
            "MATCH (f:File) RETURN f.path AS relative_path, f.language AS language, "
            "f.lines AS lines, f.sha256 AS sha256, f.size_bytes AS size_bytes, "
            "f.imports AS imports, f.external_imports AS external_imports, "
            "f.parse_error AS parse_error"
        )
        return [
            {
                "relative_path": r["relative_path"],
                "language": r["language"] or "",
                "lines": r["lines"] or 0,
                "sha256": r["sha256"] or "",
                "size_bytes": r["size_bytes"] or 0,
                "symbols": symbols.get(r["relative_path"], []),
                "imports": list(r["imports"] or []),
                "external_imports": list(r["external_imports"] or []),
                "parse_error": r["parse_error"] or "",
            }
            for r in rows
        ]

    def file_meta(self, relative_path: str) -> dict[str, Any] | None:
        """Metadata for one file (same shape as all_files() entries)."""
        c = self._c()
        row = next(
            iter(
                c.execute(
                    "MATCH (f:File {path: $p}) RETURN f.path AS relative_path, "
                    "f.language AS language, "
                    "f.lines AS lines, f.sha256 AS sha256, f.size_bytes AS size_bytes, "
                    "f.imports AS imports, f.external_imports AS external_imports, "
                    "f.parse_error AS parse_error",
                    {"p": relative_path},
                )
            ),
            None,
        )
        if row is None:
            return None
        return {
            "relative_path": row["relative_path"],
            "language": row["language"] or "",
            "lines": row["lines"] or 0,
            "sha256": row["sha256"] or "",
            "size_bytes": row["size_bytes"] or 0,
            "symbols": self.symbols_of(relative_path),
            "imports": list(row["imports"] or []),
            "external_imports": list(row["external_imports"] or []),
            "parse_error": row["parse_error"] or "",
        }

    def files_by_language(self, language: str) -> list[dict[str, Any]]:
        rows = self._c().execute(
            "MATCH (f:File {language: $lang}) "
            "RETURN f.path AS relative_path, f.language AS language, f.lines AS lines",
            {"lang": language},
        )
        return [dict(row) for row in rows]

    def dependencies_of(self, relative_path: str) -> list[str]:
        """Files that *relative_path* imports."""
        rows = self._c().execute(
            "MATCH (:File {path: $p})-[:IMPORTS]->(dep:File) RETURN dep.path AS path",
            {"p": relative_path},
        )
        return [row["path"] for row in rows]

    def dependents_of(self, relative_path: str) -> list[str]:
        """Files that import *relative_path*."""
        rows = self._c().execute(
            "MATCH (importer:File)-[:IMPORTS]->(:File {path: $p}) RETURN importer.path "
            "AS path",
            {"p": relative_path},
        )
        return [row["path"] for row in rows]

    def hub_files(self, top_n: int = 10) -> list[tuple[str, int]]:
        """Most-imported files — the architectural hubs."""
        rows = self._c().execute(
            """
            MATCH (f:File)<-[:IMPORTS]-(importer)
            RETURN f.path AS path, count(importer) AS fan_in
            ORDER BY fan_in DESC
            LIMIT $n
            """,
            {"n": top_n},
        )
        return [(row["path"], row["fan_in"]) for row in rows]

    def connected_components(self) -> list[list[str]]:
        """Groups of files that share import relationships.

        relate doesn't expose weakly-connected-components natively, so we
        fetch the full edge list and compute it in Python. This is fast enough
        for the codebases Legacy Alchemy targets (< 100k files).
        """
        edges = self._c().execute(
            "MATCH (a:File)-[:IMPORTS]->(b:File) RETURN a.path AS a, b.path AS b"
        )
        adj: dict[str, set[str]] = {}
        for row in edges:
            adj.setdefault(row["a"], set()).add(row["b"])
            adj.setdefault(row["b"], set()).add(row["a"])

        # Also add isolated nodes (no imports at all)
        all_paths = {row["relative_path"] for row in self.all_files()}
        for p in all_paths:
            adj.setdefault(p, set())

        visited: set[str] = set()
        components: list[list[str]] = []
        for start in adj:
            if start in visited:
                continue
            component: list[str] = []
            stack = [start]
            while stack:
                node = stack.pop()
                if node in visited:
                    continue
                visited.add(node)
                component.append(node)
                stack.extend(adj[node] - visited)
            components.append(component)
        return components

    def stats(self) -> dict[str, Any]:
        c = self._c()
        file_count = c.execute("MATCH (f:File) RETURN count(f) AS n").single()["n"]
        edge_count = c.execute(
            "MATCH ()-[r:IMPORTS]->() RETURN count(r) AS n"
        ).single()["n"]
        total_lines = (
            c.execute("MATCH (f:File) RETURN sum(f.lines) AS n").single()["n"] or 0
        )

        lang_rows = c.execute("MATCH (f:File) RETURN f.language AS lang, count(f) AS n")
        langs = {row["lang"]: row["n"] for row in lang_rows if row["lang"]}

        symbol_count = c.execute("MATCH (s:Symbol) RETURN count(s) AS n").single()["n"]
        call_count = c.execute("MATCH ()-[r:CALLS]->() RETURN count(r) AS n").single()[
            "n"
        ]
        meta = next(
            iter(
                c.execute(
                    "MATCH (m:Meta {key: 'resolution'}) "
                    "RETURN m.calls_total AS total, m.calls_resolved AS resolved"
                )
            ),
            None,
        )
        return {
            "files": file_count,
            "symbols": symbol_count,
            "calls": call_count,
            "calls_seen": (meta["total"] if meta else 0),
            "calls_resolved": (meta["resolved"] if meta else 0),
            "dependencies": edge_count,
            "languages": langs,
            "total_lines": total_lines,
            "components": len(self.connected_components()),
        }

    # ------------------------------------------------------------------
    # New Cypher-powered agent query methods
    # ------------------------------------------------------------------

    def cypher(
        self, statement: str, params: dict[str, Any] | None = None
    ) -> list[dict[str, Any]]:
        """Run arbitrary read-only Cypher and return rows as dicts.

        Agents use this for ad-hoc graph exploration via la_graph_cypher.
        """
        rows = self._c().execute(statement, params or {})
        return [dict(row) for row in rows]

    def files_touching(self, keyword: str) -> list[dict[str, Any]]:
        """Files that define symbols matching *keyword* (case-insensitive).

        Returns list of {path, language, symbol, lines}.
        Used by the Archaeologist to find feature boundaries.
        """
        rows = self._c().execute(
            """
            MATCH (f:File)-[:DEFINES]->(s:Symbol)
            WHERE toLower(s.name) CONTAINS toLower($kw)
            RETURN f.path AS path, f.language AS language,
                   f.lines AS lines, s.name AS symbol, s.qualname AS qualname,
                   s.kind AS kind, s.start_line AS start_line, s.end_line AS end_line
            ORDER BY f.path, s.start_line
            """,
            {"kw": keyword},
        )
        return [dict(row) for row in rows]

    def import_chain(
        self, from_path: str, to_path: str, max_depth: int = 10
    ) -> list[str] | None:
        """Shortest IMPORTS path between two files.

        Returns the ordered list of file paths, or None if unreachable.
        Used by the Logic Miner to trace data-flow across modules.
        """
        rows = self._c().execute(
            f"""
            MATCH path = shortestPath(
                (src:File {{path: $src}})-[:IMPORTS*1..{max_depth}]->(dst:File {{path: $dst}})
            )
            RETURN [n IN nodes(path) | n.path] AS chain
            LIMIT 1
            """,  # noqa: E501
            {"src": from_path, "dst": to_path},
        )
        row = next(iter(rows), None)
        return row["chain"] if row else None

    def symbols_of(self, relative_path: str) -> list[str]:
        """Qualified names of all symbols defined by a file, in source order."""
        rows = self._c().execute(
            "MATCH (:File {path: $p})-[:DEFINES]->(s:Symbol) "
            "RETURN s.qualname AS name ORDER BY s.start_line",
            {"p": relative_path},
        )
        return [row["name"] for row in rows]

    def symbol_details(self, relative_path: str) -> list[dict[str, Any]]:
        """Symbols of a file with kind and line range (for source slicing)."""
        rows = self._c().execute(
            "MATCH (:File {path: $p})-[:DEFINES]->(s:Symbol) "
            "RETURN s.qualname AS qualname, s.kind AS kind, "
            "s.start_line AS start_line, s.end_line AS end_line ORDER BY s.start_line",
            {"p": relative_path},
        )
        return [dict(r) for r in rows]

    def callees_of(
        self, relative_path: str, qualname: str | None = None
    ) -> list[dict[str, Any]]:
        """Symbols called by a symbol, or by the module-level code of a file."""
        if qualname is None:
            query = (
                "MATCH (a:File {path: $p})-[e:CALLS]->(b:Symbol) "
                "RETURN b.path AS path, b.qualname AS qualname, e.lines AS lines "
                "ORDER BY b.path, b.qualname"
            )
            params: dict[str, Any] = {"p": relative_path}
        else:
            query = (
                "MATCH (a:Symbol {id: $id})-[e:CALLS]->(b:Symbol) "
                "RETURN b.path AS path, b.qualname AS qualname, e.lines AS lines "
                "ORDER BY b.path, b.qualname"
            )
            params = {"id": f"{relative_path}::{qualname}"}
        return [dict(r) for r in self._c().execute(query, params)]

    def callers_of(self, relative_path: str, qualname: str) -> list[dict[str, Any]]:
        """Symbols (and files, for module-level code) that call a symbol."""
        rows = self._c().execute(
            """
            MATCH (a)-[e:CALLS]->(b:Symbol {id: $id})
            RETURN coalesce(a.path, '') AS path, a.qualname AS qualname, e.lines AS lines
            ORDER BY path, qualname
            """,  # noqa: E501
            {"id": f"{relative_path}::{qualname}"},
        )
        return [dict(r) for r in rows]

    def files_in_component(self, relative_path: str) -> list[str]:
        """All files in the same connected component as *relative_path*."""
        for component in self.connected_components():
            if relative_path in component:
                return component
        return [relative_path]
