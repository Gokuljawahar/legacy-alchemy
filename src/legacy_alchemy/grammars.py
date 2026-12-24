"""Grammar manager — fetch, generate, compile and load tree-sitter grammars.

Legacy Alchemy does not contain hand-written parsers. Every language is
parsed by a third-party tree-sitter grammar, built with external tools:

  git           clone the grammar repository at a pinned commit
  tree-sitter   generate ``parser.c`` when a repo does not commit it
                (``tree-sitter generate src/grammar.json``)
  zig cc        compile parser.c (+ scanner.c) to a shared library
                (installed from PyPI as ``ziglang`` — no system compiler needed)

Python only orchestrates those tools and loads the result with ctypes.

Built grammars are cached in ``$LEGACY_ALCHEMY_HOME/grammars`` (default
``~/.legacy-alchemy/grammars``), keyed by commit, so each grammar is built
once per machine.
"""

from __future__ import annotations

import ctypes
import json
import os
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

from tree_sitter import Language, Parser

CATALOG_PATH = Path(__file__).parent / "languages" / "catalog.toml"
QUERIES_DIR = Path(__file__).parent / "languages" / "queries"
TREE_SITTER_CLI_VERSION = "0.25.10"
#: beside a built grammar: the `src/` folder `tree-sitter generate` made, kept
#: so a build on another system only compiles it
GENERATED_DIR = "generated-src"

_LIB_SUFFIX = {"win32": ".dll", "darwin": ".dylib"}.get(sys.platform, ".so")


class GrammarError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# Catalog
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class GrammarSpec:
    id: str
    repo: str
    commit: str
    path: str = "."  # grammar directory inside the repo (monorepos)
    license: str = ""

    @property
    def cache_key(self) -> str:
        return f"{self.id}-{self.commit[:12]}"


@dataclass(frozen=True)
class LanguageSpec:
    id: str
    label: str
    family: str
    extensions: tuple[str, ...]
    grammar: str | None  # None => indexed but not parsed (e.g. copybooks)
    query: str | None = None  # file name in languages/queries/
    case_insensitive: bool = True
    status: str = "experimental"  # validated | beta | experimental
    notes: str = ""
    content_pattern: str = ""  # disambiguates shared extensions
    # regex: leading lines that match are blanked before parsing (COBOL CBL
    # and PROCESS compiler options); the first line that does not match ends it
    blank_leading_lines: str = ""


@dataclass(frozen=True)
class UnsupportedLanguage:
    id: str
    label: str
    extensions: tuple[str, ...]
    reason: str


@dataclass
class Catalog:
    grammars: dict[str, GrammarSpec] = field(default_factory=dict)
    languages: dict[str, LanguageSpec] = field(default_factory=dict)
    unsupported: dict[str, UnsupportedLanguage] = field(default_factory=dict)

    def by_extension(self) -> dict[str, list[str]]:
        """extension -> candidate language ids (supported first, then unsupported)."""
        out: dict[str, list[str]] = {}
        for lang in self.languages.values():
            for ext in lang.extensions:
                out.setdefault(ext.lower(), []).append(lang.id)
        for u in self.unsupported.values():
            for ext in u.extensions:
                out.setdefault(ext.lower(), []).append(u.id)
        return out


@cache
def catalog() -> Catalog:
    data = tomllib.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    cat = Catalog()
    for gid, g in data.get("grammars", {}).items():
        cat.grammars[gid] = GrammarSpec(id=gid, **g)
    for lid, entry in data.get("languages", {}).items():
        entry = dict(entry)
        entry["extensions"] = tuple(entry.get("extensions", ()))
        entry["grammar"] = entry.get("grammar") or None
        cat.languages[lid] = LanguageSpec(id=lid, **entry)
        if (
            cat.languages[lid].grammar
            and cat.languages[lid].grammar not in cat.grammars
        ):
            raise GrammarError(
                f"language {lid!r} references unknown grammar "
                f"{cat.languages[lid].grammar!r}"
            )
    for uid, u in data.get("unsupported", {}).items():
        u = dict(u)
        u["extensions"] = tuple(u.get("extensions", ()))
        cat.unsupported[uid] = UnsupportedLanguage(id=uid, **u)
    return cat


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------


def home() -> Path:
    return Path(os.environ.get("LEGACY_ALCHEMY_HOME", Path.home() / ".legacy-alchemy"))


def grammar_dir(spec: GrammarSpec) -> Path:
    return home() / "grammars" / spec.cache_key


def library_path(spec: GrammarSpec) -> Path:
    return grammar_dir(spec) / f"{spec.id}{_LIB_SUFFIX}"


def is_built(spec: GrammarSpec) -> bool:
    return library_path(spec).exists() and (grammar_dir(spec) / "meta.json").exists()


# ---------------------------------------------------------------------------
# External tools
# ---------------------------------------------------------------------------


def _run(cmd: list[str], cwd: Path | None = None, timeout: int = 3600) -> None:
    proc = subprocess.run(
        cmd,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    if proc.returncode != 0:
        raise GrammarError(
            f"{' '.join(cmd[:4])}… failed ({proc.returncode}):\n{proc.stderr[-2000:]}"
        )


def _tree_sitter_cli() -> list[str]:
    """Locate the tree-sitter CLI: env override, PATH, then npx."""
    override = os.environ.get("LEGACY_ALCHEMY_TREE_SITTER")
    if override:
        return [override]
    found = shutil.which("tree-sitter")
    if found:
        return [found]
    npx = shutil.which("npx")
    if npx:
        return [npx, "--yes", f"tree-sitter-cli@{TREE_SITTER_CLI_VERSION}"]
    raise GrammarError(
        "This grammar needs `tree-sitter generate`, but the tree-sitter CLI was not "
        "found. "
        "Install Node.js (for npx) or set LEGACY_ALCHEMY_TREE_SITTER to the CLI path."
    )


def _zig_cc() -> list[str]:
    try:
        import ziglang  # type: ignore[import-untyped]  # noqa: F401
    except ImportError as exc:  # pragma: no cover - declared dependency
        raise GrammarError(
            "The `ziglang` package is required to compile grammars."
        ) from exc
    return [sys.executable, "-m", "ziglang", "cc"]


# ---------------------------------------------------------------------------
# Build
# ---------------------------------------------------------------------------


def build(
    spec: GrammarSpec,
    *,
    force: bool = False,
    log: Callable[[str], None] = lambda _m: None,
) -> Path:
    """Clone, (generate,) compile and cache one grammar. Returns the library path."""
    if is_built(spec) and not force:
        return library_path(spec)

    out_dir = grammar_dir(spec)
    work = out_dir / "src-repo"
    if force and out_dir.exists():
        shutil.rmtree(out_dir, ignore_errors=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. git: fetch exactly the pinned commit
    if not (work / ".git").exists():
        log(f"{spec.id}: fetching {spec.repo}@{spec.commit[:10]}")
        work.mkdir(parents=True, exist_ok=True)
        _run(["git", "init", "-q"], cwd=work)
        _run(["git", "remote", "add", "origin", spec.repo], cwd=work)
        _run(["git", "fetch", "-q", "--depth", "1", "origin", spec.commit], cwd=work)
        _run(["git", "checkout", "-q", "FETCH_HEAD"], cwd=work)

    gdir = work / spec.path
    src = gdir / "src"
    generated = out_dir / GENERATED_DIR

    # 2. tree-sitter generate, only if the repo doesn't ship parser.c. Its
    # output is the same on every system, so a copy saved by an earlier
    # build (another machine's, in CI) is used instead of generating again.
    if not (src / "parser.c").exists() and (generated / "parser.c").exists():
        log(f"{spec.id}: using the parser.c generated before")
        shutil.copytree(generated, src, dirs_exist_ok=True)
    if not (src / "parser.c").exists():
        log(
            f"{spec.id}: generating parser.c (tree-sitter generate — can take many "
            f"minutes)"
        )
        if (src / "grammar.json").exists():
            _run(
                [*_tree_sitter_cli(), "generate", "src/grammar.json"],
                cwd=gdir,
                timeout=7200,
            )
        else:
            _run([*_tree_sitter_cli(), "generate"], cwd=gdir, timeout=7200)
        shutil.copytree(src, generated, dirs_exist_ok=True)

    # 3. zig cc: compile to a shared library
    sources = [src / "parser.c"]
    scanner_c, scanner_cc = src / "scanner.c", src / "scanner.cc"
    if scanner_c.exists():
        sources.append(scanner_c)
    elif scanner_cc.exists():
        sources.append(scanner_cc)
    compiler = (
        _zig_cc()
        if not scanner_cc.exists()
        else [sys.executable, "-m", "ziglang", "c++"]
    )
    lib = library_path(spec)
    log(f"{spec.id}: compiling {', '.join(s.name for s in sources)}")
    # -Wno-error=implicit-function-declaration: some upstream scanners omit
    # <ctype.h>; clang >= 16 rejects that by default, older compilers accepted it.
    _run(
        [
            *compiler,
            "-shared",
            "-O2",
            "-fPIC",
            "-w",
            "-Wno-error=implicit-function-declaration",
            f"-I{src}",
            *map(str, sources),
            "-o",
            str(lib),
        ],
        timeout=3600,
    )

    # 4. record the exported symbol name
    name = json.loads((src / "grammar.json").read_text(encoding="utf-8"))["name"]
    (out_dir / "meta.json").write_text(
        json.dumps(
            {
                "id": spec.id,
                "repo": spec.repo,
                "commit": spec.commit,
                "path": spec.path,
                "symbol": f"tree_sitter_{name}",
                "license": spec.license,
            },
            indent=2,
        ),
        encoding="utf-8",
        newline="\n",
    )
    # keep the node-types for query authoring; drop the clone to save space
    shutil.copy2(src / "node-types.json", out_dir / "node-types.json")
    shutil.rmtree(work, ignore_errors=True)
    log(f"{spec.id}: ready")
    return lib


def build_many(
    ids: list[str],
    *,
    force: bool = False,
    workers: int | None = None,
    log: Callable[[str], None] = lambda _m: None,
) -> dict[str, str]:
    """Build several grammars in parallel. Returns {grammar_id: "ok" | error}."""
    cat = catalog()
    results: dict[str, str] = {}

    def one(gid: str) -> tuple[str, str]:
        try:
            build(cat.grammars[gid], force=force, log=log)
            return gid, "ok"
        except Exception as exc:  # report, keep building the others
            return gid, str(exc)

    with ThreadPoolExecutor(max_workers=workers or min(8, os.cpu_count() or 2)) as pool:
        for gid, res in pool.map(one, ids):
            results[gid] = res
    return results


# ---------------------------------------------------------------------------
# Load
# ---------------------------------------------------------------------------

_PyCapsule_New = ctypes.pythonapi.PyCapsule_New
_PyCapsule_New.restype = ctypes.py_object
_PyCapsule_New.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_void_p]
_loaded_libs: list[ctypes.CDLL] = []  # keep DLL handles alive for the process


@cache
def load_language(grammar_id: str) -> Language:
    spec = catalog().grammars[grammar_id]
    if not is_built(spec):
        raise GrammarError(
            f"Grammar {grammar_id!r} is not built. Run `legacy-alchemy grammars build "
            f"{grammar_id}`."
        )
    meta = json.loads((grammar_dir(spec) / "meta.json").read_text(encoding="utf-8"))
    lib = ctypes.CDLL(str(library_path(spec)))
    _loaded_libs.append(lib)
    fn = getattr(lib, meta["symbol"])
    fn.restype = ctypes.c_void_p
    capsule = _PyCapsule_New(fn(), b"tree_sitter.Language", None)
    return Language(capsule)


def parser_for(grammar_id: str) -> Parser:
    return Parser(load_language(grammar_id))
