"""Deterministic import and call resolution.

Turns the raw facts from ``parsing`` (import statements, call sites) into
graph edges between files and symbols.

Rules:
  * Exact matches only. An import that cannot be resolved to exactly one
    scanned file is treated as external/unresolved; it is never guessed.
  * Call resolution is best-effort static analysis (no type inference).
    ``obj.method()`` on an arbitrary variable is not resolved, because that
    would need types. Unresolved calls are counted, not invented.

Python import roots: a file's import root is the first ancestor directory
without an ``__init__.py``. ``src/pkg/mod.py`` (with ``src/pkg/__init__.py``)
therefore has dotted name ``pkg.mod``, which is what ``import pkg.mod`` means.
The scan-root-relative dotted path (``src.pkg.mod``) is also indexed so
namespace-package style imports resolve.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import PurePosixPath

from legacy_alchemy.parsing import MODULE_SCOPE, ImportRef, SymbolDef
from legacy_alchemy.scanner import FileNode

SymbolKey = tuple[str, str]  # (relative_path, qualname)
CallerKey = tuple[str, str | None]  # qualname None => module-level code


@dataclass
class Resolution:
    import_edges: set[tuple[str, str]] = field(default_factory=set)
    external_imports: dict[str, list[str]] = field(default_factory=dict)
    call_edges: dict[tuple[CallerKey, SymbolKey], list[int]] = field(
        default_factory=dict
    )
    calls_total: int = 0
    calls_resolved: int = 0


class _ModuleIndex:
    """Maps dotted Python module names to scanned file paths."""

    def __init__(self, nodes: list[FileNode]) -> None:
        paths = {n.relative_path for n in nodes if n.language == "python"}
        self.dotted: dict[str, str] = {}  # path -> dotted name
        self.is_package: dict[str, bool] = {}  # path -> is an __init__.py
        self._root: dict[str, str] = {}  # path -> import root dir
        self._by_name: dict[str, list[str]] = {}

        for path in sorted(paths):
            p = PurePosixPath(path)
            root = p.parent
            while str(root) != "." and f"{root.as_posix()}/__init__.py" in paths:
                root = root.parent
            self._root[path] = "" if str(root) == "." else root.as_posix()

            rel = p if str(root) == "." else p.relative_to(root)
            names = [self._dotted_name(rel), self._dotted_name(p)]
            self.is_package[path] = p.name == "__init__.py"
            self.dotted[path] = names[0]
            for name in dict.fromkeys(names):  # de-duplicate, keep order
                if name:
                    self._by_name.setdefault(name, []).append(path)

    @staticmethod
    def _dotted_name(p: PurePosixPath) -> str:
        parts = list(p.with_suffix("").parts)
        if parts and parts[-1] == "__init__":
            parts.pop()
        return ".".join(parts)

    def lookup(self, name: str, importer: str) -> str | None:
        candidates = self._by_name.get(name, [])
        if len(candidates) == 1:
            return candidates[0]
        if len(candidates) > 1:
            same_root = [c for c in candidates if self._root[c] == self._root[importer]]
            if len(same_root) == 1:
                return same_root[0]
        return None

    def base_package(self, importer: str, level: int) -> str | None:
        """Dotted package that a relative import with *level* dots starts from."""
        name = self.dotted[importer]
        pkg = name if self.is_package[importer] else name.rpartition(".")[0]
        for _ in range(level - 1):
            if not pkg:
                return None
            pkg = pkg.rpartition(".")[0]
        return pkg


@dataclass
class _Binding:
    path: str
    symbol: str | None = None  # None => the binding is a whole module


def _prefixes(qualname: str) -> list[str]:
    """Enclosing scopes of *qualname*, innermost first (includes itself)."""
    parts = qualname.split(".")
    return [".".join(parts[:i]) for i in range(len(parts), 0, -1)]


def resolve(nodes: list[FileNode]) -> Resolution:
    """Resolve imports and calls for every Python file in *nodes*."""
    out = Resolution()
    index = _ModuleIndex(nodes)
    py_nodes = [n for n in nodes if n.language == "python"]

    defs: dict[str, dict[str, SymbolDef]] = {
        n.relative_path: {s.qualname: s for s in n.parsed.symbols} for n in py_nodes
    }
    # local name -> binding, per file
    bindings: dict[str, dict[str, _Binding]] = {n.relative_path: {} for n in py_nodes}

    # ---- imports ------------------------------------------------------
    for node in py_nodes:
        src = node.relative_path
        external: list[str] = []
        for ref in node.parsed.imports:
            target, binding_key, binding = _resolve_import(index, src, ref)
            if target is None:
                if (
                    ref.level == 0
                ):  # relative imports that miss are broken, not external
                    external.append(ref.module)
                continue
            if target != src:
                out.import_edges.add((src, target))
            if binding_key and binding:
                bindings[src][binding_key] = binding
        out.external_imports[src] = sorted(set(external))

    # ---- calls --------------------------------------------------------
    def follow(path: str, symbol: str, depth: int = 0) -> SymbolKey | None:
        """Find where *symbol* is really defined, following re-exports."""
        if symbol in defs.get(path, {}):
            return (path, symbol)
        head, _, tail = symbol.partition(".")
        b = bindings.get(path, {}).get(head)
        if depth >= 5 or b is None:
            return None
        if b.symbol is not None:
            return follow(b.path, b.symbol + ("." + tail if tail else ""), depth + 1)
        if tail:  # re-exported module, e.g. ``from . import sub`` then ``sub.func``
            return follow(b.path, tail, depth + 1)
        return None

    def resolve_target(src: str, caller: str, target: str) -> SymbolKey | None:
        local = defs[src]
        parts = target.split(".")

        # self.method() / cls.method()
        if parts[0] in ("self", "cls") and len(parts) == 2 and caller != MODULE_SCOPE:
            for scope in _prefixes(caller):
                if scope in local and local[scope].kind == "class":
                    cand = f"{scope}.{parts[1]}"
                    if cand in local:
                        return (src, cand)
            return None

        # bare name: nested defs, then module-level defs, then imports
        if len(parts) == 1:
            scopes = [] if caller == MODULE_SCOPE else _prefixes(caller)
            for scope in scopes:
                if scope in local and local[scope].kind != "class":
                    cand = f"{scope}.{target}"
                    if cand in local:
                        return (src, cand)
            if target in local:
                return (src, target)
            b = bindings[src].get(target)
            if b is not None and b.symbol is not None:
                return follow(b.path, b.symbol)
            return None

        # Class.method / Outer.inner defined in this file
        if target in local:
            return (src, target)

        # module alias: longest bound prefix wins (``a.b.func`` before ``a.func``)
        for i in range(len(parts) - 1, 0, -1):
            b = bindings[src].get(".".join(parts[:i]))
            if b is not None and b.symbol is None:
                return follow(b.path, ".".join(parts[i:]))

        # imported class used as ``Imported.method()``
        b = bindings[src].get(parts[0])
        if b is not None and b.symbol is not None:
            return follow(b.path, b.symbol + "." + ".".join(parts[1:]))
        return None

    for node in py_nodes:
        src = node.relative_path
        for call in node.parsed.calls:
            out.calls_total += 1
            dst = resolve_target(src, call.caller, call.target)
            if dst is None:
                continue
            caller_key: CallerKey = (
                src,
                None if call.caller == MODULE_SCOPE else call.caller,
            )
            out.call_edges.setdefault((caller_key, dst), []).append(call.line)
            out.calls_resolved += 1

    return out


def _resolve_import(
    index: _ModuleIndex, src: str, ref: ImportRef
) -> tuple[str | None, str | None, _Binding | None]:
    """Return (target_file, local_binding_name, binding) for one import."""
    if ref.level:
        pkg = index.base_package(src, ref.level)
        if pkg is None:
            return None, None, None
        base = ".".join(p for p in (pkg, ref.module) if p)
    else:
        base = ref.module

    # plain ``import a.b.c [as x]``
    if ref.name is None:
        target = index.lookup(base, src)
        if target is None:
            return None, None, None
        return target, ref.alias or ref.module, _Binding(target)

    # ``from base import *``
    if ref.name == "*":
        target = index.lookup(base, src) if base else None
        return target, None, None

    # ``from base import name``: submodule first, otherwise a symbol in base
    sub_name = ".".join(p for p in (base, ref.name) if p)
    sub = index.lookup(sub_name, src)
    local_name = ref.alias or ref.name
    if sub is not None:
        return sub, local_name, _Binding(sub)
    target = index.lookup(base, src) if base else None
    if target is None:
        return None, None, None
    return target, local_name, _Binding(target, ref.name)
