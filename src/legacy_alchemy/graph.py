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

import json
from pathlib import Path
from typing import Any

import relate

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

    def __enter__(self) -> "CodeGraph":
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
            "CREATE CONSTRAINT file_path_unique IF NOT EXISTS FOR (f:File) REQUIRE f.path IS UNIQUE",
            "CREATE CONSTRAINT symbol_name_unique IF NOT EXISTS FOR (s:Symbol) REQUIRE (s.name, s.kind) IS UNIQUE",
            "CREATE INDEX file_language IF NOT EXISTS FOR (f:File) ON (f.language)",
        ]:
            try:
                c.execute(stmt)
            except Exception:
                pass   # constraint/index may already exist

    # ------------------------------------------------------------------
    # Building
    # ------------------------------------------------------------------

    def build(self, nodes: list[FileNode]) -> None:
        """Populate the graph from a list of scanned FileNodes.

        Runs inside a single transaction for atomicity.
        """
        c = self._c()
        self._ensure_schema()

        # Clear existing data
        c.execute("MATCH (n) DETACH DELETE n")

        # Build a module-name index for import resolution (same logic as before)
        module_index: dict[str, str] = {}
        for node in nodes:
            mod = (
                node.relative_path
                .replace("/", ".")
                .removesuffix(".py")
                .lstrip(".")
            )
            module_index[mod] = node.relative_path
            module_index[Path(node.relative_path).stem] = node.relative_path

        c.autocommit = False

        # --- Upsert File nodes ---
        for node in nodes:
            c.execute(
                """
                MERGE (f:File {path: $path})
                SET f.language   = $language,
                    f.lines      = $lines,
                    f.sha256     = $sha256,
                    f.size_bytes = $size_bytes
                """,
                {
                    "path":       node.relative_path,
                    "language":   node.language,
                    "lines":      node.lines,
                    "sha256":     node.sha256,
                    "size_bytes": node.size_bytes,
                },
            )

        # --- Symbol nodes + DEFINES edges ---
        for node in nodes:
            for sym in node.symbols:
                kind = "function"   # Python AST gives us functions & classes
                c.execute(
                    """
                    MERGE (s:Symbol {name: $name, kind: $kind})
                    WITH s
                    MATCH (f:File {path: $path})
                    MERGE (f)-[:DEFINES]->(s)
                    """,
                    {"name": sym, "kind": kind, "path": node.relative_path},
                )

        # --- IMPORTS edges ---
        for node in nodes:
            for imp in node.imports:
                target = module_index.get(imp)
                if target is None:
                    for key, val in module_index.items():
                        if imp.endswith(key) or key.endswith(imp):
                            target = val
                            break
                if target and target != node.relative_path:
                    c.execute(
                        """
                        MATCH (src:File {path: $src}), (dst:File {path: $dst})
                        MERGE (src)-[:IMPORTS]->(dst)
                        """,
                        {"src": node.relative_path, "dst": target},
                    )

        c.commit()
        c.autocommit = True

    # ------------------------------------------------------------------
    # Persistence  (relate writes are immediate; save() is a no-op)
    # ------------------------------------------------------------------

    def save(self, legacy_dir: Path) -> None:
        """No-op — relate writes are immediate and durable."""
        pass

    def load(self, legacy_dir: Path) -> bool:
        """Open the .rl store (creates it if absent). Returns True if already existed."""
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
        rows = self._c().execute(
            "MATCH (f:File) RETURN f.path AS relative_path, f.language AS language, "
            "f.lines AS lines, f.sha256 AS sha256, f.size_bytes AS size_bytes"
        )
        result = []
        for row in rows:
            result.append({
                "relative_path": row["relative_path"],
                "language":      row["language"] or "",
                "lines":         row["lines"] or 0,
                "sha256":        row["sha256"] or "",
                "size_bytes":    row["size_bytes"] or 0,
                "symbols":       [],   # loaded separately when needed
                "imports":       [],
            })
        return result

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
            "MATCH (importer:File)-[:IMPORTS]->(:File {path: $p}) RETURN importer.path AS path",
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
        edge_count = c.execute("MATCH ()-[r:IMPORTS]->() RETURN count(r) AS n").single()["n"]
        total_lines = c.execute(
            "MATCH (f:File) RETURN sum(f.lines) AS n"
        ).single()["n"] or 0

        lang_rows = c.execute(
            "MATCH (f:File) RETURN f.language AS lang, count(f) AS n"
        )
        langs = {row["lang"]: row["n"] for row in lang_rows if row["lang"]}

        return {
            "files":        file_count,
            "dependencies": edge_count,
            "languages":    langs,
            "total_lines":  total_lines,
            "components":   len(self.connected_components()),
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
                   f.lines AS lines, s.name AS symbol
            ORDER BY f.path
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
            """,
            {"src": from_path, "dst": to_path},
        )
        row = next(iter(rows), None)
        return row["chain"] if row else None

    def symbols_of(self, relative_path: str) -> list[str]:
        """Return all symbol names defined by a file."""
        rows = self._c().execute(
            "MATCH (:File {path: $p})-[:DEFINES]->(s:Symbol) RETURN s.name AS name",
            {"p": relative_path},
        )
        return [row["name"] for row in rows]

    def files_in_component(self, relative_path: str) -> list[str]:
        """All files in the same connected component as *relative_path*."""
        for component in self.connected_components():
            if relative_path in component:
                return component
        return [relative_path]
