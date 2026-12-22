"""An agent's input, built from the index and the source on disk, and the
check that it is still current before a result is saved (task 17).

Hashes and line counts are taken from the files on disk when the context is
issued, the same way indexing computes them, so a citation is checked against
the text the agent was shown. `changed_since` hashes them again before a spec
is saved; comparing a hash the agent echoes would prove nothing.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from legacy_alchemy.contracts.specs import AnalystInput, ContextFile, module_key
from legacy_alchemy.services.query import QueryService

#: Languages whose files are only included by others (context, not modules).
INCLUDE_ONLY = frozenset({"copybook"})
#: Longer files are cut in the prompt; the agent reads the rest with its tools.
MAX_SOURCE_LINES = 800


def read_file(root: Path, relative_path: str) -> tuple[str, int, str]:
    """(sha256, line count, text) of a file below *root*, as indexing counts."""
    target = (root / relative_path).resolve()
    if not target.is_relative_to(root.resolve()) or not target.is_file():
        raise FileNotFoundError(f"source not found: {relative_path}")
    raw = target.read_bytes()
    text = raw.decode("utf-8", errors="replace")
    return hashlib.sha256(raw).hexdigest(), text.count("\n") + 1, text


def modules(graph: QueryService) -> list[str]:
    """Files that get a spec: not include-only, with at least one unit the
    index found (an unparsed JCL file or an empty `__init__.py` has none)."""
    return sorted(
        f["relative_path"]
        for f in graph.all_files()
        if f["language"] not in INCLUDE_ONLY and f["symbols"]
    )


def numbered(text: str, limit: int = MAX_SOURCE_LINES) -> str:
    lines = text.split("\n")
    shown = "\n".join(
        f"L{n}: {line.rstrip(chr(13))}" for n, line in enumerate(lines[:limit], 1)
    )
    if len(lines) > limit:
        shown += f"\n... {len(lines) - limit} more lines; read the file for them"
    return shown


def analyst_input(
    graph: QueryService,
    run_id: int,
    module_path: str,
    *,
    unit: Sequence[str] = (),
    dependency_specs: Mapping[str, str] | None = None,
    feedback: Sequence[str] = (),
) -> AnalystInput:
    """The Analyst's input for *module_path*: the module and every file it may
    cite (its includes, and the other files of its call cycle), each hashed
    from disk now."""
    root = graph.source_root
    meta = graph.file_meta(module_path)
    if meta is None:
        raise KeyError(f"not in the index: {module_path}")
    cited = [module_path, *graph.includes_of(module_path)]
    cited += [p for p in unit if p not in cited]
    files: list[ContextFile] = []
    sources: dict[str, str] = {}
    for path in cited:
        sha, lines, text = read_file(root, path)
        files.append(ContextFile(path=path, sha256=sha, lines=lines))
        sources[path] = numbered(text)
    symbols = graph.symbol_details(module_path)
    for s in symbols:
        s["calls"] = graph.callees_of(module_path, s["qualname"])
        s["called_by"] = graph.callers_of(module_path, s["qualname"])
    context: dict[str, Any] = {
        "language": meta["language"],
        "parse_error": meta["parse_error"],
        "rule_id_prefix": f"BR-{module_key(module_path)}-",
        "symbols": symbols,
        "module_level_calls": graph.callees_of(module_path),
        "depends_on": graph.dependencies_of(module_path),
        "used_by": graph.dependents_of(module_path),
        "call_cycle": [p for p in unit if p != module_path],
        "dependency_specs": dict(dependency_specs or {}),
        "sources": sources,
    }
    if feedback:
        context["feedback"] = list(feedback)
    return AnalystInput(
        run_id=run_id,
        module_path=module_path,
        language=meta["language"],
        files=tuple(files),
        context=context,
    )


def disk_hash(root: Path, relative_path: str) -> str | None:
    """The file's sha256 now, or None when it is gone."""
    try:
        return read_file(root, relative_path)[0]
    except FileNotFoundError:
        return None


def spec_is_current(
    root: Path, module_path: str, source_sha256: str, cited: Mapping[str, str]
) -> bool:
    """True when the module and every file in *cited* (path -> hash: the
    files the Analyst was given and the files the spec cites) still hash as
    they did when the spec was written."""
    if disk_hash(root, module_path) != source_sha256:
        return False
    return all(disk_hash(root, p) == sha for p, sha in cited.items())


def changed_since(root: Path, files: Iterable[ContextFile]) -> list[str]:
    """Paths whose content on disk differs from the hash in *files* (or that
    are gone)."""
    out: list[str] = []
    for f in files:
        try:
            sha, _lines, _text = read_file(root, f.path)
        except FileNotFoundError:
            out.append(f.path)
            continue
        if sha != f.sha256:
            out.append(f.path)
    return out
