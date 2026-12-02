# Design: legacy-alchemy-core

Implements `requirements.md`. Builds on the existing code; names the files that change.

## 1. Architecture

```
                 ┌────────────────────────── Kiro (model + agent mode) ───────────────────────────┐
                 │  steering: orchestrator · discovery · explainer · planner · migrator · verifier │
                 └───────────────▲──────────────────────────────────────────────────┬─────────────┘
                                 │ MCP tools (la_*)                                 │ hooks
                 ┌───────────────┴────────────┐                                     ▼
 CLI (click) ───►│  services (application)    │                          legacy-alchemy parse/test
                 │  discovery · query · tasks │
                 └──┬─────────────┬───────────┘
                    │             │
        ┌───────────▼───┐   ┌─────▼────────────┐      ┌────────────────────┐
        │ parsers/      │   │ store/           │      │ graph/             │
        │ registry      │   │ StateRepository  │      │ GraphRepository    │
        │ python (ast)  │   │ SQLite + migr.   │      │ relate impl        │
        └───────────────┘   └──────────────────┘      └────────────────────┘
```

Rules:
- Dependencies point downward only. `cli.py` and `mcp_server.py` are thin adapters over `services/`.
- Python code does deterministic work and persistence. The Kiro model does reasoning, and writes results back through validated MCP tools.
- Agents never import `relate`, `sqlite3` or `sqlite_utils`.

### Target package layout (new in bold)

```
src/legacy_alchemy/
  cli.py  mcp_server.py  init.py  install.py          (existing, slimmed)
  scanner.py                                          (existing; file walking + hashing only)
  parsers/        base.py  registry.py  languages/python.py                       **new**
  store/          base.py  sqlite.py  migrations/NNNN_*.sql                       **new**
  graph/          __init__.py  legacy.py  resolver/  base.py  relate_repo.py  builder.py   **new**
  services/       discovery.py  query.py  tasks.py  runs.py                       **new**
  agents/
    contracts.py  registry.py  orchestrator.py                                    **new / extended**
    archaeologist.py logic_miner.py spec_writer.py    (existing, become personas' tool helpers)
    roles/ …                                          (existing 17, become lenses)
  resources/steering/*.md                                                         **new**
  state.py                                            (existing; becomes a thin shim, then deprecated)
  graph/legacy.py                                     (the existing CodeGraph, moved with git mv; graph/__init__.py
                                                       re-exports it lazily so `from legacy_alchemy.graph import
                                                       CodeGraph` still works and importing graph.resolver does not
                                                       import relate)
```

`graph.py` and `state.py` keep their public classes during migration so the 21 existing tests and MCP tools stay green. They delegate to the new repositories.

## 2. Parser layer (R1)

### Normalized model (`parsers/base.py`)

Frozen dataclasses, JSON-serializable.

```python
@dataclass(frozen=True)
class Span:            path: str; start_line: int; end_line: int

@dataclass(frozen=True)
class Entity:
    kind: Literal["module", "class", "function", "method"]
    name: str
    qualified_name: str            # "pkg.mod.Class.method"
    span: Span
    parent: str | None             # qualified_name of enclosing entity
    signature: str | None
    docstring: str | None
    decorators: tuple[str, ...] = ()
    bases: tuple[str, ...] = ()    # classes only, unresolved text

@dataclass(frozen=True)
class ImportRef:  source: str; target: str; names: tuple[str, ...]; aliases: tuple[tuple[str, str], ...]
                  level: int; line: int; scope: str; top_level: bool
@dataclass(frozen=True)
class CallSite:   caller: str; callee_text: str; line: int          # "self.save", "utils.fmt"
@dataclass(frozen=True)
@dataclass(frozen=True)
class Diagnostic: path: str; line: int | None; message: str

@dataclass(frozen=True)
class ParsedFile:
    path: str; language: str; sha256: str; lines: int
    entities: tuple[Entity, ...]; imports: tuple[ImportRef, ...]
    calls: tuple[CallSite, ...]; diagnostics: tuple[Diagnostic, ...]

@dataclass(frozen=True)
class ParsedProject:
    root: str; files: tuple[ParsedFile, ...]
    unparsed_languages: tuple[str, ...]; parser_versions: Mapping[str, str]   # no dependencies: see Resolution
```

A parser returns **unresolved** names (`callee_text`, `bases`, import targets). Resolution is a separate deterministic step (§3) so parsers stay simple per language and resolution rules live in one place.

### Interface

```python
class LanguageParser(Protocol):
    language: ClassVar[str]               # "python"
    extensions: ClassVar[tuple[str, ...]] # (".py",)
    version: ClassVar[str]
    def parse_file(self, relative_path: str, source: str) -> ParsedFile: ...
```

The interface is per file so the framework owns walking, `.legacyignore`, hashing and incremental skipping. A parser that needs project-wide context may also implement `parse_project(root, files) -> ParsedProject`. The framework prefers it when present.

### Registry (`parsers/registry.py`)

- `parsers/languages/` is a package. On first use the registry imports every module in it (`pkgutil.iter_modules`) and collects classes that implement the protocol and decorate themselves with `@register`. Dropping in `languages/java.py` is enough.
- Third-party parsers can register through the entry-point group `legacy_alchemy.parsers` (no new dependency, `importlib.metadata`).
- `get_parser_for(path)` maps extension to parser. Duplicate extensions raise at load time with both module names.
- Unregistered extensions yield a `ParsedFile` with no entities (R1.5). The existing `SUPPORTED_LANGUAGES` table moves to a `languages/_extensions.py` map that still names the 15 languages.

### Python parser (`languages/python.py`)

- `ast.parse` once per file; one `NodeVisitor` tracks a scope stack. It emits module, class, function and method entities with `lineno` / `end_lineno`, signature text via `ast.unparse` of the args, docstring, decorators, base-class text.
- Imports: `Import`, `ImportFrom` including `level` for relative imports and the imported names.
- Calls: `ast.Call` where the func is `Name` or a dotted `Attribute` chain. Dynamic calls (subscripts, call results) are recorded as `callee_text = "<dynamic>"`.
- `SyntaxError` becomes a `Diagnostic` and an otherwise empty `ParsedFile` (R1.4).
- Dependency classification: `sys.stdlib_module_names` (3.10+) for stdlib, project module index for internal, else third_party.

### As built (T4)

Deviations from the sketch above, and details it did not settle:

- `parse_file(relative_path, source)` takes no `Path`, so a parser cannot touch the file system. `ParsedFile.sha256` is left empty by parsers and filled by the framework (`parsers/lookup.py: parse_bytes`) from the raw bytes, so it always equals the scanner's hash.
- `ImportRef` gained `aliases` (`import a as b`, `from m import x as y`), `scope` (qualified name of the enclosing entity) and `top_level` (a direct statement of the module body, not inside `def`, `class`, `if` or `try`). `top_level` exists so the scanner can keep its historical behaviour exactly.
- `ParsedProject` gained `unparsed_languages` (R1.5) and carries `parser_versions`.
- Module layout: `parsers/base.py` (model, protocol), `registry.py`, `lookup.py` (`language_for`, `parse_bytes`, no scanner import), `project.py` (`parse_project`, imports the scanner), `languages/python.py`, `languages/_extensions.py` (the 15-language table).
- Registration: `@register` only marks a class (own attribute, so subclasses are not picked up). A `ParserRegistry` imports every non-underscore module of its package and the `legacy_alchemy.parsers` entry points, then adds marked classes defined in those modules. A module that fails to import is recorded in `registry.load_errors` and the rest still load. A conflicting extension or language raises `ParserRegistryError` naming both classes.
- Dependency `kind` in `parse_project` is a coarse test: an import is `internal` if its first component equals a directory name or file stem in the project, or if it is relative. Exact resolution is T5.
- Python parser: a function directly inside a class is a `method`; a function inside a method is a `function`. A span starts at the first decorator. A syntax error yields a diagnostic plus the module entity only. `super().x()` is kept as callee text `super().x`. `SyntaxWarning`s from `ast.parse` are suppressed.
- The scanner now delegates to the registry. `FileNode.symbols` and `imports` are derived from parser output with the old semantics (golden-file test `tests/test_scanner_parity.py`).

### Conformance tests

`tests/parsers/test_conformance.py` is parametrized over `registry.all_parsers()`. Each parser ships fixtures under `tests/parsers/fixtures/<language>/` and an `expected.json`. A new language gets the whole suite by existing. This also enforces R1.6 (no network, checked by running the suite with sockets disabled via a fixture).

## 3. Code graph (R2)

### Identity

`node_id = f"{relative_path}::{qualified_name}"`. This replaces today's `(name, kind)` symbol identity, which merges every `main` in the repo.

### Schema (relate)

```
(:Module   {id, path, language, lines, sha256})
(:Class    {id, name, qname, path, start_line, end_line})
(:Function {id, name, qname, path, start_line, end_line, is_method})
(Module)-[:DEFINES]->(Class|Function)       (Class)-[:DEFINES]->(Function)
(Module)-[:IMPORTS {line}]->(Module)
(Function)-[:CALLS {line, resolution}]->(Function|Class)
(Class)-[:INHERITS {line}]->(Class)
```

For backward compatibility with the existing steering file and role agents, a `File` label is kept as a second label on `Module` nodes during migration, and `Symbol` is dropped once roles are ported to the repository interface (T-tracked in tasks). The `la_graph_cypher` tool is unchanged apart from the documented schema.

### Resolution (`graph/resolver/`, as built in T5)

`resolve(ParsedProject) -> ResolvedProject` is pure: no relate, no SQLite, no file access (tested by importing it in a clean interpreter). The builder (T8) persists its result. Agents never call it.

**Dependencies are resolver output, not parser output.** T4 had the parser tag each import `internal`/`stdlib`/`third_party` by name matching. That field, `ParsedProject.dependencies` and the `Dependency` type are removed from `parsers/`. `ResolvedProject.dependencies` carries `kind` in `internal | stdlib | third_party | unresolved`, plus `target_path` and a `resolution` label, computed from real module resolution.

**Identity.** `node_id = path::qualified_name`. Qualified names come from the file path relative to the analysis root (`src/pkg/mod.py` is `src.pkg.mod`), not from import roots, so ids do not depend on guessing which directory is on `sys.path`. A second definition with the same qualified name in the same file (property setter, `typing.overload`, `if/else` definitions) gets `#2`, `#3`. The first keeps the plain id, so ids stay stable while the order of the redefinitions does. Every scanned file gets a module node: an unparsed language (no parser) gets a bare module node with `parse_status = "unparsed"`.

**Labels.**

| Label | Meaning |
|---|---|
| `exact` | Python's own binding rules decide the target |
| `heuristic` | a stated rule chose a likely target and it can be wrong; never present as fact |
| `unresolved` | no target in the project (external, builtin, dynamic) or several equally good ones and the resolver refuses to pick; `candidates` lists them |

An edge is `unresolved` exactly when `dst_id` is empty. A chain takes the weakest label of its steps (`import json` that hits a local `json.py` makes every call through it `heuristic`).

**Import roots.** A dotted name is looked up under: the analysis root; the parent of every top-level regular package (so a `src/` layout works); and the importing file's own directory when it is not a package (script semantics). A name found as different files under two roots is `unresolved: ambiguous-module`. A package beats a module of the same name in one directory (`exact: package-over-module`). A project module named like a stdlib module resolves to the local file as `heuristic: shadows-stdlib`. There is **no suffix matching**. Limitation: packages below the root need `__init__.py` to be recognised as import roots; otherwise pass the real import root to `analyze`.

**Name resolution for calls and base classes**, in order:
1. A definition or import binding in the visible scopes, innermost first. Enclosing class scopes are skipped from inside a method, as in Python. A name both defined and imported in one scope is `unresolved: multiple-bindings`. Two imports binding one name to different targets are `unresolved: ambiguous-binding`.
2. `self.x` / `cls.x` in a method: the class, then its bases left to right. Own method `exact: self-method`; one base `exact: inherited`; several bases `heuristic: mro-approx`; a base that is external or unresolved makes a miss `unresolved: external-base`. **If any project subclass, at any depth, redefines `x`, the call may run the override, so the label drops to `heuristic: may-be-overridden`** (an existing heuristic keeps its own reason) and `candidates` lists the overriding definitions. A subclass on a different branch does not count, and `super().x()` and `Class.x(self)` name their target, so they stay `exact`.
3. `super().x`: single resolved base `exact: super-single-base`, several `heuristic: super-mro-approx`.
4. `module.name`, `Class.member`, re-exports through a package `__init__` (`exact: reexport`), and submodules.
5. `from m import *`: names defined in a project module are `heuristic: star-import`; two stars supplying one name are `unresolved: ambiguous-star`; a name that might come from a star-imported module we cannot see (external, partial) is `unresolved: possible-star-import:<module>`. A star import that shadows a builtin is not detected.
6. Builtins: `unresolved: builtin`.
7. A bare name no scope binds: exactly one module-level function or class of that name in the project is `heuristic: unique-name`; several are `unresolved: ambiguous-name`.
8. `receiver.method()` with an unknown receiver (two-part names only): one method of that name in the project is `heuristic: unique-method-name`; several are `unresolved: ambiguous-method`; none or a longer chain is `unresolved: unknown-receiver`.

External targets are `unresolved: external:stdlib` or `external:third_party`, with `dst_ref` set to the dotted name with import aliases expanded (`np.zeros` becomes `numpy.zeros`). A call through a dynamic expression is `unresolved: dynamic`.

**Reason codes** are a closed vocabulary, asserted by a test (`REASONS` in `tests/graph/test_resolver_project.py`): `containment, module, submodule, relative, relative-in-namespace-dir, package-over-module, shadows-stdlib, namespace-package, scope, import, module-attr, reexport, star-import, class-member, self-method, inherited, mro-approx, super-single-base, super-mro-approx, unique-name, unique-method-name, redefined:N, may-be-overridden` (resolved); `dynamic, builtin, external:stdlib, external:third_party, unknown-name, ambiguous-name, ambiguous-method, ambiguous-module, ambiguous-star, ambiguous-binding, multiple-bindings, unknown-receiver, attribute-not-found, external-base, module-not-found, relative-beyond-root, name-not-in-module, partial-module, possible-star-import:<m>, base-not-a-class, dynamic-base, function-attribute, call-of-module, import-cycle, super-outside-class` (unresolved). Persisting stores `reason` and `candidates` with each edge.

**Known limits.** Polymorphism is modelled only through project subclasses: a subclass outside the project, or one created at run time, cannot be seen, so an `exact: self-method` is exact with respect to the project. A call to a hook that only subclasses define (template method) finds no definition in the class and is `unresolved: attribute-not-found`; the subclasses that define it are not listed. Variables are not typed, so `obj.method()` is only ever a heuristic or a refusal. Calls to a class resolve to the class node, not `__init__`. Names bound by assignment (`log = ...`) are not nodes, so `log.info()` is `unknown-receiver`. The builtin list is `dir(builtins)` of the running interpreter.

**Mutation check.** `python tests/graph/mutation_check.py` applies each of these edits to the resolver in turn and fails unless `tests/graph` then fails. A pattern that is not found is an error, not a skip. It must report 11 of 11 caught before a resolver change is merged.

| # | Mutation (what the resolver would do wrong) | Caught by |
|---|---|---|
| 1 | pick the first of several same-named functions | `test_two_mains_unimported_call_is_refused` |
| 2 | pick the first of several same-named methods | `test_same_method_name_on_two_classes_is_refused_for_an_unknown_receiver` |
| 3 | label a unique-method-name match `exact` | `test_method_name_that_exists_once_is_a_heuristic` |
| 4 | make class-body names visible inside methods | `test_class_body_names_are_not_visible_inside_methods` |
| 5 | label a star-import match `exact` | `test_name_supplied_by_one_star_import_is_a_heuristic` |
| 6 | label a local module shadowing the stdlib `exact` | `test_local_module_shadowing_the_stdlib_is_a_heuristic` |
| 7 | report a name missing from a partial module as undefined | `test_star_import_of_a_partial_module_is_refused` |
| 8 | treat two bases as single inheritance | `test_inherited_method_with_two_bases_is_only_a_heuristic` |
| 9 | keep a self call `exact` although a subclass overrides it | `test_self_call_that_a_subclass_overrides_is_only_a_heuristic` |
| 10 | look for overrides in direct subclasses only | `test_override_two_levels_down_still_counts` |
| 11 | pick the first of two import roots instead of refusing | `test_same_package_name_under_two_import_roots_is_refused` |

**Parse errors and partial files.** A file with parse diagnostics keeps its module node, flagged `parse_status = "partial"`, and its symbols are *unknown*, not absent. The rules that follow from that:
- a name looked up in a partial module and not found is `unresolved: partial-module`, never `name-not-in-module`;
- a star import of a partial module makes unknown names `possible-star-import:<path>(partial)`;
- persisting (T8) stores `parse_status` and the diagnostics with the file;
- showing (T17): every place that lists a file's symbols or answers from it marks a partial file, for example `service.py (partial: SyntaxError at line 3, symbols may be missing)`, and an answer must not say a symbol does not exist in such a file. T17 has a test for this wording. **Interim marker (before T8 and T17).** `scan` carries the first diagnostic as `FileNode.parse_error` (not part of `to_dict`), `analyze` stores it as `agent_memory` key `parse_partial:<path>` (agent `scanner`), and `ask` reads it with `MigrationState.partial_files()`. An answer then starts with a banner (`Partial files: N file(s) did not parse, so their symbols are unknown, not absent. This answer may be incomplete.` plus one line per file) and a file in a findings list is annotated `(partial: SyntaxError at line 3, symbols may be missing)`, the wording T17 specified. Nothing is added when every file parsed. `search`, `spec show` and `status` still describe a broken file as having no symbols; T8 replaces the interim storage with `parse_status`, and T17 generalises the wording to the new answer format.

### Repository interface (`graph/base.py`)

```python
class GraphRepository(Protocol):
    def replace_files(self, project_id: int, files: Iterable[str], parsed: ResolvedProject) -> None
    def entity(self, node_id: str) -> EntityView | None
    def find_entities(self, text: str, kinds: Sequence[str] = (), limit: int = 20) -> list[EntityView]
    def callers(self, node_id: str, depth: int = 1) -> list[EdgeView]
    def callees(self, node_id: str, depth: int = 1) -> list[EdgeView]
    def dependencies_of(self, path: str) -> list[str]
    def dependents_of(self, path: str) -> list[str]
    def import_chain(self, src: str, dst: str, max_depth: int = 10) -> list[str] | None
    def hubs(self, top_n: int = 10) -> list[tuple[str, int]]
    def topological_order(self, paths: Sequence[str]) -> list[list[str]]   # SCC-aware layers, leaves first
    def read_cypher(self, statement: str, params: Mapping[str, Any] | None = None) -> list[dict[str, Any]]
    def stats(self) -> GraphStats
```

`graph/relate_repo.py` is the only module importing `relate`. `read_cypher` runs on a connection opened with `read_only=True`, so the engine rejects writes (R2.6, verified in the spike). The existing MCP tool advertises read-only today. This enforces it in one place.

`topological_order` feeds the Planner. It condenses cycles into one layer. It replaces the `networkx` connected-components fallback, which lets us drop `networkx` later (needs your approval then).

### Incremental build (`graph/builder.py`, R2.7)

1. Scanner lists files and `sha256` (existing behaviour).
2. Compare with `source_files.sha256`. Changed or new files are parsed. Deleted files are removed.
3. Entities and edges for those files are replaced in SQLite (canonical).
4. The relate index is updated for the same files: delete nodes where `path IN changed`, re-insert, then re-resolve edges whose targets are in changed files (found via `edges.dst_ref`).
5. `analyze --force` re-parses everything. `graph rebuild` drops the relate index and rebuilds it from SQLite, with no re-parse (§4.1).

Writes use batched `UNWIND $rows` Cypher (2,000 rows per statement). The relate spike (below) confirmed this works.

**Spike results** (relate-db 1.2.0, script kept outside the repo, synthetic graph, 3 CALLS edges per function):

| Operation | Result |
|---|---|
| 3,000 nodes, per-row `MERGE` in one transaction | 0.22 s |
| 3,000 nodes, one `UNWIND` statement | 0.06 s |
| 50,000 nodes, batched `UNWIND` | 1.0 s |
| 150,000 edges, batched `UNWIND` with `MATCH` on both ends | 4.3 s |
| `DETACH DELETE` of 5 files' nodes by `path IN $p` | 0.03 s |
| Rollback of an open transaction | works |
| Write on a `read_only=True` connection | rejected by the engine (`WriteOnReadOnlyAccessDatabase`) |
| Hard kill (`os._exit`) inside one uncommitted transaction (delete, partial insert, Meta update) | reopened store holds the old data and old generation |
| Hard kill after a per-batch commit | reopened store holds a partial update (2,000 of 6,000 nodes) |
| Single transaction: delete all, 50,000 nodes, 150,000 edges, Meta | 24.5 s (about 5x the empty-store autocommit load) |
| Fetch 150,000 edges from relate, then sort and SHA-256 | 0.8 s plus 0.1 s |
| Redirect one edge, edge count unchanged | edge checksum changed |

Consequences: (1) a full rebuild of a 50k-function project is about 5 s of relate time, so `graph rebuild` is cheap and rebuild-instead-of-repair is the default recovery. (2) Per-row inserts are not needed. (3) Read-only enforcement uses a `read_only=True` connection, which is stronger than the keyword filter I first proposed, so `read_cypher` opens its own read-only connection and the keyword filter is dropped. Caveat: synthetic data, Python only, one machine. Real parse and resolve time will dominate and is not measured here.

## 4. State store (R3)

### Source of truth

SQLite is canonical for parsed facts (entities, edges) and all modernization state. relate is a derived traversal index, rebuildable at any time. Edges live in two places by design, which buys incremental updates, rebuild-without-reparse, SQL joins between tasks and entities, and the ability to swap the graph engine. The cost is a consistency problem, handled by §4.1.

### 4.1 Consistency between SQLite and relate

Rules:

1. **Write order.** SQLite first, then relate. In one SQLite transaction the builder writes the new entities and edges, bumps `graph_state.generation`, sets `graph_state.status='dirty'`, and inserts the affected paths into `graph_pending`. After that commit it applies the same change to relate in **one relate transaction**: delete the affected paths' nodes, insert the new nodes and edges in `UNWIND` batches, and set `(:Meta).generation`, all before a single `commit()`. The invariant is that relate holds either the old data with the old generation, or the full new data with the new generation, and never a mix. Only after the relate commit does the builder delete the `graph_pending` rows and set `status='synced'` in SQLite. A crash or relate failure at any earlier point leaves `dirty` and the pending rows in SQLite. Because the data and the generation share one relate transaction, a crash cannot leave current data under a stale generation, so `graph check` does not report `stale` for a correct graph.

   Spike evidence (relate-db 1.2.0, `os._exit(137)` in a child process): with delete, a partial insert and the `Meta` update in one uncommitted transaction, the reopened store held the old 6,000 nodes and old generation. With one commit per batch, it held 2,000 nodes, a mixed state. So atomicity depends on using a single transaction, and the builder must not commit per batch.

   **Full rebuilds do not use one big transaction.** Rewriting 50,000 nodes and 150,000 edges in one transaction (delete all, re-insert, Meta) took 24.5 s in the spike, against about 5 s for autocommit inserts into an empty store, with a 631 MB peak (an upper bound: that process had also built the original graph). `graph rebuild` and `ensure()` on a missing or corrupt store instead build into `code.rl.new` and then `os.replace()` it over `code.rl`, which is atomic on one filesystem. Incremental updates are small and use the single transaction. When the changed-file ratio is high enough that the transaction is slower than a rebuild, the builder uses the rebuild path. The benchmark (§4.2) sets that threshold.
2. **Retry from SQLite.** Every command that needs the graph first calls `GraphSync.ensure()`. If `status='dirty'`, it re-applies the pending paths from SQLite (delete those paths' nodes in relate, re-insert from SQLite rows). This is idempotent. If the retry fails twice, it stops with the error and the repair command.
3. **One-command rebuild.** `legacy-alchemy graph rebuild` drops the relate index and rebuilds it entirely from SQLite, with no re-parse. The same function backs `ensure()` when the relate file is missing or corrupt. About 5 s at 50k functions (spike).
4. **Consistency check.** `legacy-alchemy graph check` (and `GraphSync.verify()`) compares:
   - generation in `graph_state` and in the relate `Meta` node,
   - node counts per label and edge counts per kind in both stores,
   - **content checksums**: a SHA-256 over the sorted tuples `(id, label, path, start_line, end_line)` for nodes and `(src_id, kind, dst_id, line, resolution)` for edges, computed identically from SQLite rows and from relate. Counts and a sample cannot detect an edge that was redirected instead of deleted: the counts stay equal, and a 200-edge sample out of 150,000 hits one changed edge about 0.13% of the time. The checksum changes if any tuple changes,
   - a deterministic sample of 200 node ids and 200 edges (the ids with the smallest hash of `id + seed`; the default seed is fixed, and `--seed N` selects a different slice), checking presence in the other store.
   The sample is kept to report *which* ids differ once a mismatch is found. Checksums run in `graph check` and after every rebuild, not in `ask`.
   It reports `ok`, `stale` (generation behind, fixable by retry) or `diverged` (counts, checksum or sample differ).
5. **`ask` and the MCP read tools verify first.** They run the cheap generation and count comparison before answering. On `stale` they run the retry automatically. On `diverged`, or if the retry fails, they stop and print the mismatch (which counts or checksums differ, which sample ids are missing) and `legacy-alchemy graph rebuild`. They never answer from a graph that fails the check. The checksum and sample checks run in `graph check` and after every rebuild, not on every `ask`, to keep `ask` fast. A relate store altered outside the builder with equal counts and an equal generation is therefore caught by `graph check` and not by `ask`. That is a deliberate trade-off: relate is written only by the builder, so such a change needs someone editing the store by hand.
6. **Direction of truth.** If the stores disagree, SQLite wins, and nothing is ever copied from relate into SQLite.

7. **Cost of the check on `ask`.** Measured on the spike graph (50,000 functions, 150,000 edges; SQLite in memory with indexes on `(project_id, kind)`; relate opened read-only):

   | Step | Time |
   |---|---|
   | Open relate (once per process; `ask` already pays this today) | about 475 ms |
   | SQLite per-kind counts for entities and edges | about 38 ms |
   | relate node count, edge count, `Meta` generation lookup | about 2 ms total |
   | **Added by the check** | **about 40 ms** |

   The check is a few `GROUP BY` counts plus one generation read. Opening relate is the dominant cost and is not new. The sample check (200 ids and 200 edges) is excluded from `ask` for that reason. Limits of this number: warm cache, in-memory SQLite, synthetic ids, one machine. A file-backed SQLite on a cold cache will be slower, so the benchmark in §4.2 re-measures it, and the check gets a budget there. If the budget is exceeded, the fallback is to compare only `generation` on `ask` (one row from each store) and run counts in `graph check`.

Tables (added to migration 0003):

```sql
graph_state(project_id INTEGER PK FK, generation INT, status TEXT,   -- synced | dirty
            entity_count INT, edge_count INT, synced_at TEXT)
graph_pending(project_id FK, path TEXT, generation INT, PRIMARY KEY(project_id, path))
```

### 4.2 Crash-recovery tests and performance budgets

**Crash window test.** Deleting the relate file is only the rebuild test. The recovery test kills a real process inside the write window:

1. A test helper runs the build in a **subprocess**. Before running, it monkeypatches `RelateGraphRepository.replace_files` (in the child only, so no fault-injection code ships in `src/`) to call `os._exit(137)` immediately on entry. This is a hard exit, with no `finally`, no `atexit`, no connection close, which matches a `kill -9` at that point.
2. Case A, **between the SQLite commit and the relate transaction**: the child dies on entry to `replace_files`. Parent asserts: SQLite has the new entities and edges, `graph_state.status='dirty'`, `graph_pending` lists the changed paths, and relate holds exactly the old data and old generation.
3. Case B, **inside the relate transaction**: the patched method runs the delete and the first `UNWIND` batch (fixture larger than 2,000 rows), then dies before `commit()`. The assertion is the invariant, not a specific batching behaviour: relate holds **either exactly the old data with the old generation, or exactly the new data with the new generation, never a mix**. With a single transaction the expected outcome is the old data (spike), and the test accepts either, so it still passes if relate's commit behaviour changes. Any third outcome, such as partial nodes or new data under the old generation, fails the test and means the builder committed per batch.
4. Case C, **after the relate commit, before `graph_pending` is cleared**: the child dies once `replace_files` returns. Parent asserts that relate data and generation are new, SQLite is still `dirty` with pending rows, and recovery is an idempotent re-apply that leaves relate unchanged.
5. For each case the parent then runs `GraphSync.ensure()` through `ask`, and asserts: status `synced`, `graph_pending` empty, and `graph check` returns `ok` with equal counts and an equal sample. For cases A and B it also asserts that, before `ensure()` runs, relate does **not** match SQLite, so the test fails if the crash did not happen in the window. In case C relate already matches, and the test asserts `status='dirty'` instead.
6. Rebuild test (separate): delete the relate store (`code.rl`), run `graph rebuild`, assert `ok`.
7. Divergence tests (separate). (a) Delete one edge directly in relate: counts differ, `graph check` returns `diverged`, and `ask` prints the mismatch and does not answer. (b) **Redirect** one edge directly in relate so the counts stay equal: `graph check` returns `diverged` through the checksum. The test also asserts that the 200-edge sample alone would have passed, which documents why the checksum exists. (c) Change one edge's `resolution` property: `diverged`. For (b) and (c), `ask` is not expected to notice (§4.1 rule 5), and the test asserts exactly that, so the limitation stays visible.
8. Atomic swap test: kill a `graph rebuild` child while it builds `code.rl.new`. Assert `code.rl` is untouched and the next `graph rebuild` succeeds, ignoring the stale `.new` file.

Subprocess tests are marked `slow` and run in CI on Linux. Windows `os._exit` behaviour is not verified.

**Measured budgets (first Phase 3 graph task, before the graph is wired into `ask`).** The spike numbers are synthetic. Before the budgets are fixed, a benchmark task runs on at least one real legacy repository and records, per phase:

- scan and hash,
- parse (Python `ast`),
- resolve (imports and calls),
- SQLite write,
- relate write,
- `graph rebuild` from SQLite (temp-file build plus swap),
- single-transaction incremental update at 1%, 10% and 50% of files changed, to set the rebuild-instead threshold,
- `graph check` including checksums, on both stores,
- `ask` check cost with a file-backed, cold-cache SQLite,
- peak memory.

The results are written to `docs/analysis/benchmarks.md`. Budgets are then set at 1.5 times the measured value, recorded in this design, and enforced by a non-blocking benchmark test that warns above budget. Until measured, the 5 s rebuild, the 40 ms `ask` check and the 0.9 s relate-side checksum are estimates and not requirements. The SQLite-side checksum cost has not been measured at all. The task records the repository's commit SHA and line count, and fails if it has fewer than 50,000 Python lines. Repository choice: see Q6.

### Repository (`store/base.py`)

Small protocols per aggregate, one `Store` facade:

```python
class Store(Protocol):
    projects: ProjectRepo; files: FileRepo; entities: EntityRepo; edges: EdgeRepo
    tasks: TaskRepo; runs: RunRepo; decisions: DecisionRepo
    legacy: LegacyStateRepo        # modules, business_rules, pipeline, agent_memory (existing)
    def __enter__(self) -> "Store": ...
    def __exit__(self, *exc: object) -> None: ...   # commit/rollback + close
```

`store/sqlite.py` uses stdlib `sqlite3` (WAL, busy_timeout as today), parameterized queries only, a `?`-style SQL kept in one module. Another engine means a second implementation of the same protocols. No new dependency. `sqlite-utils` stays for `MigrationState` until it is ported (then it can be dropped, with your approval).

### Migrations (`store/migrations/`)

- Files `NNNN_name.sql`, applied in order inside a transaction, recorded in `meta.schema_version` (the existing key) and `schema_migrations(version, name, applied_at, checksum)`.
- `0001` and `0002` reproduce the current baseline and v2 (`CREATE TABLE IF NOT EXISTS`). On a database whose `meta.schema_version` is already 2, they are skipped. Existing data is untouched.
- `0003` adds the new tables. Later changes are new files. Down-migrations are not supported. Backup is a copy of `state.db` taken automatically before any migration run (`state.db.bak-v<from>`).
- Concurrency: one writer (WAL). MCP server and CLI open short-lived connections.

### As built (T6)

Package `legacy_alchemy/store/`: `models.py` (plain records, no engine types), `base.py` (one protocol per aggregate plus `Store`), `repos.py` (all application SQL, `?` parameters only), `sqlite.py` (`SqliteStore`), `migrate.py` and `migrations/NNNN_*.sql`. `open_store(path)` is the only place that names the engine.

Differences from the sketch above:

- **No `legacy` repository.** `MigrationState` keeps its own sqlite-utils connection for `modules`, `business_rules`, `pipeline` and `agent_memory` until T14 ports it. It no longer creates its schema: `_open_db` runs the store migrator first, so there is one schema authority.
- **Sessions.** `open_store` returns an open session. Leaving the `with` block commits, an exception rolls back, the connection is always closed. `store.transaction()` is a savepoint and nests. Repositories never commit. Foreign keys are on for every connection. `Store` exposes the repositories as read-only properties, so an implementation may narrow their types. Integrity and CHECK violations surface as `StoreError`, never as `sqlite3` errors. Duplicate-tolerant inserts use `ON CONFLICT ... DO NOTHING`, not `OR IGNORE`, which would also swallow CHECK violations.
- **Repositories.** `projects`, `files`, `entities`, `edges`, `tasks`, `runs`, `decisions`. Lists are `for_project(...)`. `edges.replace_all` replaces a whole project's edges, because resolution is whole-project. `entities.find` matches the text literally (`%`, `_` escaped) and ranks an exact name first. `TaskStatus` is a `StrEnum`. The status machine and the verifier gate are T16; T6 only stores the status.
- **Schema additions to the table list below:** `dependencies` (resolver output: `kind` in `internal|stdlib|third_party|unresolved`, `target_file_id` set exactly for internal ones), `edges.reason`, `edges.candidates_json`, `source_files.parse_status`, and CHECK constraints for every enumerated column, for span order, for "an edge has a target exactly when it is not unresolved", and for "a task cannot depend on itself". Deleting a file cascades to its entities, the edges into and out of them, and its dependencies.

Migration rules, as built (`store/migrate.py`):

- Each migration runs in one `BEGIN IMMEDIATE` transaction with its bookkeeping (`meta.schema_version`, a `schema_migrations` row with the file's SHA-256). A failure rolls the whole migration back.
- **Legacy databases are adopted.** A database written before T6 has `meta.schema_version` but no `schema_migrations`. Its versions are recorded with `adopted = 1` and not re-run. 0001 and 0002 are idempotent, so a version row that lags its tables is also safe.
- **Backup** with SQLite's online backup API (WAL contents included) to `state.db.bak-v<from>`, never overwriting an existing file (`.2`, `.3`, ...). Nothing is written before the version check and the backup, so the backup is exactly what was on disk and a refused database is untouched.
- **Refusals:** a database newer than the code (`SchemaTooNew`), an edited migration that was already applied (`ChecksumMismatch`), migration files with gaps.
- **Concurrency:** the version check, adoption and backup happen under one write lock; each migration re-checks the version under its own lock and skips if another process applied it. Switching to WAL needs an exclusive lock and does not use the busy timeout, so `enable_wal` retries with backoff (also used by `MigrationState`).
- A test pins the SHA-256 of each shipped migration, so editing one fails in CI before it fails on a user's database.

**Legacy durability fix.** With sqlite-utils 4.2 on Python 3.14, some calls commit by themselves and others leave an implicit transaction open, which `close()` rolled back. Measured on the pre-T6 code: on a fresh database every write was lost unless `save()` ran first, including the v2 version bump; on a migrated database, business rules written right after `register_modules` were lost. `analyze` was not affected (it calls `save()` after every stage). `MigrationState.close()` now commits. The class stays non-transactional by design; atomic work goes through the store.

**Verification.** `python tests/store/mutation_check.py` breaks 13 guarantees one at a time and requires the store tests to fail for each: 13 of 13 caught. The race "another process migrated meanwhile" is tested deterministically by interleaving two connections; the subprocess test (six processes) depends on timing and mainly exercises the WAL switch.

### New tables (migration 0003)

```sql
projects(id INTEGER PK, name TEXT, root_path TEXT, source_root TEXT, created_at TEXT)

source_files(id PK, project_id FK, path TEXT, language TEXT, sha256 TEXT, lines INT,
             size_bytes INT, parser TEXT, parser_version TEXT, parsed_at TEXT,
             diagnostics_json TEXT, UNIQUE(project_id, path))

entities(id PK, project_id FK, file_id FK, node_id TEXT UNIQUE, kind TEXT, name TEXT,
         qualified_name TEXT, parent_id INT NULL, start_line INT, end_line INT,
         signature TEXT, docstring TEXT, decorators_json TEXT)
  INDEX(project_id, qualified_name), INDEX(file_id), INDEX(name)

edges(id PK, project_id FK, kind TEXT,                -- IMPORTS | CALLS | DEFINES | INHERITS
      src_entity_id INT FK, dst_entity_id INT NULL FK, dst_ref TEXT,
      line INT, resolution TEXT)                      -- exact | heuristic | unresolved
  INDEX(src_entity_id), INDEX(dst_entity_id), INDEX(kind)

mod_tasks(id PK, project_id FK, title TEXT, kind TEXT,        -- e.g. extract, rename, upgrade, port, test
          target_node_id TEXT, scope_json TEXT,               -- allowed files/entities
          status TEXT, priority INT, plan_json TEXT,
          created_by_run INT FK, branch TEXT, result_json TEXT,
          created_at TEXT, updated_at TEXT)
task_deps(task_id FK, depends_on_id FK, PRIMARY KEY(task_id, depends_on_id))

agent_runs(id PK, project_id FK, agent TEXT, persona TEXT NULL, lens TEXT NULL,
           parent_run_id INT NULL FK, task_id INT NULL FK, contract TEXT,
           input_json TEXT, output_json TEXT, status TEXT,   -- started|succeeded|failed|rejected
           error TEXT, started_at TEXT, finished_at TEXT)

decisions(id PK, project_id FK, task_id INT NULL FK, run_id INT NULL FK,
          kind TEXT,                                          -- decision | note | risk | assumption
          body TEXT, author TEXT, created_at TEXT)
```

Task status machine, enforced in `TaskRepo.transition`:

```
proposed → approved → in_progress → verifying → done
              │            │            └──────→ failed
              └→ rejected  └────────────────────→ failed
failed → approved (retry, new run)      any → blocked (dependency failed)
```

`approved` is set only by a human (CLI `legacy-alchemy plan approve <id>` or an explicit user instruction recorded as a decision). Agents cannot self-approve (R4.5).

Existing `modules.status` keeps tracking analysis. Modernization status lives only in `mod_tasks`. `modules` is folded into `source_files` in a later migration, not in this iteration.

## 5. Agent layer (R4)

### Runtime model

An "agent" is the triple **steering file + allowed tool list + input/output contract**. The Kiro model executes it. Python provides: data tools, contract validation, run recording. No agent logic is a hand-written reasoner.

Lifecycle of one run, identical for every agent:

1. `la_run_start(agent, input_json, parent_run_id?, task_id?) → run_id` validates `input_json` against the agent's input contract.
2. The agent reads data with read tools, reasons, and may write via its allowed write tools.
3. `la_run_finish(run_id, output_json, status)` validates against the output contract. A malformed payload is rejected with the failing field path, and the run is marked `rejected`, not silently stored (R4.3).

### Contracts (`agents/contracts.py`)

Dataclasses with `from_dict` validation (stdlib, no pydantic). Common envelope `{ "contract": "<name>@1", "run_id": int, "parent_run_id": int|null, "task_id": int|null, ... }`. References use `Ref = {path, start_line, end_line, node_id?}`.

| Agent | Responsibility | Reads | Writes | Input | Output |
|---|---|---|---|---|---|
| **Orchestrator** | Classify a request, choose the first agent, hand off, track chain | run history, task list | agent_runs | `UserRequest {text, project}` | `RoutingDecision {intent, agent, reason, input: <next contract>}` |
| **Discovery** | Run parsers via tool, build graph, summarize structure | parser output, graph stats | summary decision, `source_files`/entities (through the service, not the model) | `DiscoveryRequest {source_dir, force}` | `DiscoveryReport {languages[], file_count, entity_counts, hubs[], entry_points[Ref], unparsed_languages[], diagnostics[]}` |
| **Explainer** | Answer "how does X work" with evidence | entities, callers/callees, source excerpts, business rules | answer record, decisions | `ExplainRequest {question, focus_node_ids[], lens?}` | `Explanation {answer_md, claims[{text, refs[Ref]}], entities_used[], confidence, open_questions[]}` |
| **Planner** | Propose an ordered plan for a module | graph (`topological_order`, dependents), tests present, business rules | `mod_tasks`, `task_deps` (status `proposed`) | `PlanRequest {target_paths[], goal, constraints[]}` | `ModernizationPlan {tasks[{title, kind, target, scope, rationale, depends_on[], risk, verify_with[]}], ordering_rationale}` |
| **Migrator** | Execute **one** approved task, in scope, on a branch | task, source excerpts, steering/spec guidance | edits to files in scope, `result_json`, status `verifying` | `MigrateRequest {task_id}` | `MigrationResult {task_id, branch, files_changed[], summary, deviations[], notes}` |
| **Verifier** | Check tests and behavior parity after the step | test runner output, diff, baseline | `result_json`, status `done`/`failed`, decisions | `VerifyRequest {task_id, migration_run_id}` | `Verification {task_id, passed, tests{before, after}, parity_checks[{name, passed, evidence}], regressions[], recommendation: accept|retry|rollback}` |

Handoff rules:
- Orchestrator → X: the Orchestrator output's `input` field is exactly X's input contract, validated before X starts.
- Planner → Migrator: only through `mod_tasks`. The Migrator receives a `task_id`, never free text.
- Migrator → Verifier: automatic. The Migrator's steering requires calling the Verifier next. `la_task_update` refuses `done` unless a succeeded Verifier run with `passed=true` is linked to the task.
- Verifier `rollback` is a recommendation. The user performs or confirms reverts.
- Depth limit: a chain longer than 6 runs without user-visible output halts and asks the user.

### Existing code placement (D3, D4)

Personas (deterministic helper stays, steering supplies the model persona):

| Existing module | Folds into | Python role after change | Steering file |
|---|---|---|---|
| `archaeologist.py` | Discovery | tier/summary **seed** data tool (`la_discovery_seed`) the model refines | `archaeologist.md` (new, Q2) |
| `logic_miner.py` | Explainer | candidate business-rule **seed** (regex hits) the model confirms or rejects | `logic-miner.md` (new, Q2) |
| `spec_writer.py` | Planner | renders LAS and plan documents from recorded results | `spec-writer.md` (new, Q2) |

`analyze` keeps running the same three modules in the same order, so the CLI behaves as before. Their `run(...)` signatures are unchanged.

Role lenses (the 17 existing agents). A lens is an Explainer/Planner/Verifier context preset (its keywords, its graph queries, its checklist). `ask --role X` keeps selecting a lens.

| Parent agent | Lenses (role ids) |
|---|---|
| Explainer | `backend_engineer`, `frontend_engineer`, `api_designer`, `database_admin`, `data_engineer`, `ml_engineer`, `business_analyst`, `documentation_writer` |
| Planner | `solution_architect`, `tech_lead`, `devops_engineer`, `cloud_engineer`, `platform_engineer` |
| Verifier | `qa_engineer`, `security_engineer`, `performance_engineer`, `sre` |

Implementation: `RoleAgent` gets a `parent_agent` class attribute and its graph access moves from `CodeGraph._cypher` to `GraphRepository`. `Finding` stays and is embedded in `Explanation.claims`/notes. **Deletion:** all 17 are imported by `roles/registry.py` and reachable via `ask`, so none is provably unused. I propose deleting none now. After the ported lenses have run in Phase 3, I'll list any lens with zero hits across the `agent_runs` table and ask you before removing.

## 6. Kiro integration (R5)

### Steering files (`.kiro/steering/`, shipped from `resources/steering/`)

| File | Inclusion | Content |
|---|---|---|
| `legacy-alchemy.md` (exists) | auto | tool catalogue, graph schema, workflow. Updated for new tools and schema. `greet` never appears. |
| `agent-orchestrator.md` | auto | routing table, handoff rules, depth limit, how to start/finish runs |
| `agent-discovery.md`, `agent-explainer.md`, `agent-planner.md`, `agent-migrator.md`, `agent-verifier.md` | manual (pulled in by the orchestrator via `#`) | role, allowed tools, procedure, exact output JSON, refusal rules |
| `archaeologist.md`, `logic-miner.md`, `spec-writer.md` | manual | persona instructions that extend Discovery/Explainer/Planner |
| `lens-<role_id>.md` (17) | manual | generated from each `RoleAgent`'s description, keywords and checklist, so they cannot drift |
| `conventions.md` | always | citation format `path:start-end`, never invent a reference, never parse source yourself, one task at a time |

Each file has front-matter with `name` and `description`. `install` copies these from package resources (R5.6). The Python string `STEERING_CONTENT` is deleted.

### How each agent is invoked through Kiro's model

There is no API call from Python. Two paths, both inside Kiro:

1. **Chat/agent mode** (primary). The user talks to Kiro. `agent-orchestrator.md` (auto-included) instructs Kiro to classify the request, call `la_run_start`, load the matching steering file, use only that agent's tools, and finish with `la_run_finish`.
2. **Hook-triggered**. A hook prompts Kiro with a fixed instruction (e.g. "re-run Discovery for changed files").

The CLI cannot call the model (hard constraint). So `legacy-alchemy ask` produces deterministic evidence and a Kiro-ready prompt (see §7). Open question Q1 covers whether a Kiro CLI shell-out is acceptable.

### MCP tools

Existing 13 stay. New (all take `directory`):

| Tool | Kind | Purpose |
|---|---|---|
| `la_entity_find(text, kinds?, limit?)` | read | search entities by name/qualified name |
| `la_entity_get(node_id)` | read | entity detail with span |
| `la_callers(node_id, depth?)` / `la_callees(...)` | read | call graph with `resolution` and line |
| `la_source_excerpt(path, start_line, end_line, context?)` | read | numbered lines from disk, path-confined to the source root |
| `la_plan_order(paths[])` | read | dependency-ordered layers for planning |
| `la_task_list(status?)` / `la_task_get(id)` | read | tasks and deps |
| `la_task_propose(plan_json)` | write | create `proposed` tasks (Planner) |
| `la_task_update(id, status, result_json?)` | write | enforces state machine and verifier gate |
| `la_run_start` / `la_run_finish` | write | run recording and contract validation |
| `la_decision_add(kind, body, task_id?, run_id?)` | write | notes/decisions |
| `la_discovery_seed`, `la_rule_candidates(path?)` | read | persona seed data |

`la_source_excerpt` rejects paths that resolve outside the source root. Write tools write only to SQLite. Source edits by the Migrator happen through Kiro's normal file tools, restricted by steering to the task `scope_json` and verified by comparing `git diff --name-only` against it in the Verifier step.

### Hooks (`.kiro/hooks/`)

| Hook | Trigger | Action |
|---|---|---|
| `reparse-on-save` | save of `src/**/*.py` (pattern follows project languages) | run `legacy-alchemy parse --changed` (incremental) |
| `tests-on-save` | save of `tests/**/*.py` | run `pytest -q --no-cov` on that file |
| `verify-reminder` | task moved to `verifying` | prompt Kiro to run Verifier for the task |

I'll create these with Kiro's hook tool in Phase 3 rather than hand-writing the file format.

### Modernization transforms (R5.4)

`src/` contains no rewrite logic. A task's `kind` selects guidance, not code: `.kiro/specs/` and steering describe how to perform, for example, "extract function" or "replace deprecated API". The Migrator follows task `plan_json` plus those documents. Per-kind guidance files live in `.kiro/steering/transforms/<kind>.md` and are added as needed.

## 7. Query interface (R6)

`legacy-alchemy ask "<question>"` flow:

1. **Preconditions.** Missing init or analysis prints the next command and exits 1 without a traceback (R6.3).
2. **Orchestrator route** (`agents/orchestrator.py`, deterministic): classify intent from the question with the existing keyword scorer extended with entity detection. Identifiers in the question (`foo`, `Class.method`, `path.py`) are looked up via `find_entities`. Intents: `explain`, `plan`, `status`, `verify`, `discover`. Selected lens candidates come from the existing `router.route`.
3. **Evidence build** (`services/query.py`, deterministic): for each matched entity, collect span, signature, docstring, callers, callees (depth 1, with resolution), source excerpt (bounded, default 40 lines), related business-rule candidates, and applicable lens findings.
4. **Output.** Rich markdown:
   - `Routing`: intent, agent, lenses.
   - `Evidence`: per entity `path:start-end`, excerpt, `Called by: a.py:12, b.py:40`, `Calls: …`.
   - `Findings`: the existing `Finding` sections with file references upgraded to `path:line` where an entity is known.
   - `Hand to Kiro`: a ready prompt that names the steering file to load and includes the entity ids, so Kiro's model produces the narrative answer.
5. Records an `agent_runs` row (`agent=orchestrator`, output = routing decision). `--no-save` skips writing the topic spec and skips the run record.

Inside Kiro, the same service is exposed as MCP `la_ask`, so a chat question runs steps 2 to 3 and the model writes the answer with the same references. All references come from graph spans, so they can be checked. A claim without a `Ref` is rejected by the `Explanation` contract.

`--role`, `--list-roles`, `--max-roles`, `--no-save` are unchanged.

## 8. Developer workflow (R7)

### Add a parser
1. Create `src/legacy_alchemy/parsers/languages/<lang>.py` with a class implementing `LanguageParser`, decorated `@register`.
2. Add fixtures and `expected.json` under `tests/parsers/fixtures/<lang>/`.
3. Run `pytest tests/parsers -k <lang>`. The conformance suite picks it up automatically.
No other file changes.

### Add an agent
1. Add its contracts to `agents/contracts.py`, and an entry in `agents/registry.py` (name, tools, input/output contract names).
2. Add `resources/steering/agent-<name>.md`.
3. Add contract round-trip tests. `legacy-alchemy install --force` refreshes steering.

### Add a lens (existing role style)
Subclass `RoleAgent` with a `parent_agent`, add to `roles/registry.py`. The `lens-<role>.md` steering file is generated by `legacy-alchemy steering sync`.

### Add a steering file
Put it in `src/legacy_alchemy/resources/steering/` with front-matter. `steering sync --check` (used in CI and pre-commit) fails if the repo `.kiro/steering/` differs from the package copy.

### Add a migration
`store/migrations/NNNN_name.sql`, plus a test that migrates a fixture DB from the previous version.

### Add a command
Add a function in `cli/` command module (the single `cli.py` is split by group when it grows; this iteration only adds `parse`, `plan`, `graph`, `steering`, `ask` upgrades). The command calls a service and prints.

### Run everything locally
```bash
uv venv && source .venv/bin/activate && uv pip install -e ".[dev]"
pytest && ruff check src tests && mypy src
legacy-alchemy init && legacy-alchemy analyze ./examples/sample
legacy-alchemy ask "how does checkout work?"
legacy-alchemy install .     # then restart MCP servers in Kiro
```

The README "How to contribute" section will carry these steps in Phase 3.

### New CLI commands (additive)

| Command | Purpose |
|---|---|
| `parse [--changed]` | run parsers and update SQLite + graph incrementally |
| `graph rebuild` | rebuild relate from SQLite, no re-parse |
| `graph check` | compare SQLite and relate (§4.1), exit non-zero on `stale` or `diverged` |
| `plan list|show|approve|reject` | inspect and approve modernization tasks |
| `steering sync [--check]` | sync packaged steering to `.kiro/steering/` |
| `runs list|show` | inspect agent runs and handoff chains |

No existing command is renamed or removed.

## 9. Testing and quality

- Test first per task. Consistency tests follow §4.2: hard process kill (`os._exit`) at three points in the write window, rebuild after deleting relate, and divergence detected by `ask`.
- Test first per task. Unit tests for parser, resolver, contracts, state machine, migrations (in-memory SQLite, fixture DB at v2). Graph repository tests run against relate in `tmp_path`. A fake `GraphRepository` lets agent and service tests run without relate.
- A guard test fails if any module outside `graph/relate_repo.py` imports `relate`, and if any `src` file imports `openai`, `anthropic`, `requests`, `httpx` or `urllib.request` (R5.2).
- Keep the existing 21 tests as the regression net. Add tests for `search`, `ask`, `install` and the MCP tools, which have none today.
- Coverage is reported (existing `addopts`), no threshold set until you ask for one.

## 10. Risks

| Risk | Mitigation |
|---|---|
| relate and SQLite diverge | write order and retry (§4.1), generation marker, `graph check`, `ask` refuses to answer from a failing graph; relate is rebuildable in about 5 s at 50k functions |
| relate batch performance | verified in spike (§3), not a risk at this scale |
| Large single relate transaction is slow and memory-heavy | full rebuilds use temp-file build plus atomic swap; incremental updates use one transaction; the benchmark sets the switch-over threshold |
| Counts and sample miss a redirected edge | content checksums in `graph check` (§4.1), tested with a redirect that keeps counts equal |
| Call resolution heuristics mislead the model | every edge carries `resolution`, steering tells agents to cite it and never state heuristic edges as fact |
| Model skips contract steps | validation lives in MCP tools (`la_run_finish`, `la_task_update`), so bad outputs are rejected server-side |
| Migrator edits outside scope | Verifier compares `git diff --name-only` with `scope_json`, mismatch fails the task |
| Steering drift between package and `.kiro/` | `steering sync --check` in CI |
| 17 lens steering files bloat context | `manual` inclusion, loaded only on demand |
| Existing `.legacy-alchemy/` DBs from before migration | automatic backup before migration, v2 to v3 is additive |
