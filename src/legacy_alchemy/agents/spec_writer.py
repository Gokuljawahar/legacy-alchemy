"""The Spec Writer — prepares context for, validates, and stores LLM-written specs.

Legacy Alchemy does not call an LLM itself. The spec text is written by the
model of the coding agent driving the MCP server (e.g. Kiro). This module is
the deterministic half of that loop:

  pending_modules()  which modules still need a spec, dependencies first, so
                     a module's context can include its dependencies' specs
  build_context()    everything the LLM needs for one module, taken from the
                     code graph and the source: symbols, calls, imports,
                     dependents, dependency specs, numbered source
  validate_spec()    required sections present, every business rule cites
                     source lines that exist
  save_spec()        writes .legacy-alchemy/specs/<name>.md, records the
                     source hash, stores the rules, marks the module SPEC_READY
  reconcile()        after a re-analysis, keeps specs whose source is
                     unchanged and sends changed modules back for rewriting

A spec is tied to the SHA-256 of the source it was written from (stored in a
header comment), so it is only rewritten when that source changes.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from legacy_alchemy.graph import CodeGraph
from legacy_alchemy.scanner import source_lines
from legacy_alchemy.state import MigrationState, ModuleStatus

SPECS_DIR = "specs"
MAX_SOURCE_LINES = 800  # larger files: the LLM reads the rest via la_read_source
MAX_DEP_PURPOSE_CHARS = 600
MAX_SPEC_BYTES = 200_000

REQUIRED_SECTIONS = [
    "Purpose",
    "Responsibilities",
    "Business Rules",
    "Inputs and Outputs",
    "Dependencies",
    "Data Access",
    "Error Handling",
    "Migration Notes",
    "Open Questions",
]

SPEC_TEMPLATE = """\
# Spec: `{path}`

## Purpose
One or two paragraphs: what this module does and why it exists, in business terms.

## Responsibilities
- One bullet per distinct responsibility, naming the symbol(s) that implement it.

## Business Rules
- Each rule as a plain statement of behaviour, ending with its source lines,
  e.g. (L42-L57)
- Write "None found." if the module has no business logic.

## Inputs and Outputs
Parameters, return values, files, records, screens, messages.

## Dependencies
What it relies on (from the context) and what relies on it, and why.

## Data Access
Tables, files, datasets, queues it reads or writes, with the operation. "None." if none.

## Error Handling
How failures are detected, reported and recovered.

## Migration Notes
Language-specific constructs, hidden coupling, state, and risks for a rewrite.

## Open Questions
Anything the code does not make clear. "None." if none.
"""

INSTRUCTIONS = """\
Write a Language-Agnostic Spec for this module using exactly the section
headings in `template`. Rules:
1. Base every statement on `context` and `source`. Do not invent behaviour.
   If the source is truncated, call la_read_source for the missing lines.
2. Every bullet under "## Business Rules" must end with the source lines it
   comes from, as (L<n>) or (L<start>-L<end>), using the line numbers shown.
3. Describe behaviour, not syntax, so the spec works for any target language.
4. Use `dependency_specs` to describe what called modules do; do not re-derive them.
5. Put anything uncertain under "## Open Questions" instead of guessing.
Then call la_spec_write with the full Markdown. If it returns errors, fix them
and call la_spec_write again.
"""

_HEADER_RE = re.compile(r"^<!-- legacy-alchemy: (.*?) -->\n", re.S)
_CITATION_RE = re.compile(r"\(L(\d+)(?:\s*-\s*L?(\d+))?\)")
_SECTION_RE = re.compile(r"^##\s+(.+?)\s*$", re.M)


# ---------------------------------------------------------------------------
# Paths and header
# ---------------------------------------------------------------------------


def spec_filename(relative_path: str) -> str:
    return relative_path.replace("/", "__").replace("\\", "__") + ".md"


def spec_path(legacy_dir: Path, relative_path: str) -> Path:
    return legacy_dir / SPECS_DIR / spec_filename(relative_path)


def read_header(path: Path) -> dict[str, str]:
    """Metadata from a spec file's header comment ({} if absent)."""
    if not path.exists():
        return {}
    m = _HEADER_RE.match(path.read_text(encoding="utf-8"))
    if not m:
        return {}
    return dict(kv.split("=", 1) for kv in m.group(1).split() if "=" in kv)


def _strip_header(text: str) -> str:
    return _HEADER_RE.sub("", text, count=1)


def source_root(state: MigrationState, project_dir: Path) -> Path:
    """Analysed source root; relative roots are relative to the project."""
    root = Path(state.source_root or ".")
    return (root if root.is_absolute() else project_dir / root).resolve()


# ---------------------------------------------------------------------------
# Ordering
# ---------------------------------------------------------------------------


def _dependency_order(graph: CodeGraph, paths: list[str]) -> list[str]:
    """*paths* ordered so a file's internal dependencies come before it.

    Import cycles are broken deterministically (alphabetical)."""
    wanted = set(paths)
    deps: dict[str, set[str]] = {p: set() for p in paths}
    for row in graph.cypher(
        "MATCH (a:File)-[:IMPORTS]->(b:File) RETURN a.path AS a, b.path AS b"
    ):
        if row["a"] in wanted and row["b"] in wanted and row["a"] != row["b"]:
            deps[row["a"]].add(row["b"])

    order: list[str] = []
    done: set[str] = set()
    remaining = sorted(paths)
    while remaining:
        ready = [p for p in remaining if deps[p] <= done]
        if not ready:  # cycle: take the first and move on
            ready = [remaining[0]]
        for p in ready:
            order.append(p)
            done.add(p)
        remaining = [p for p in remaining if p not in done]
    return order


def pending_modules(
    graph: CodeGraph, state: MigrationState, legacy_dir: Path
) -> list[str]:
    """Modules that need a spec (none yet, or source changed), dependencies first."""
    todo: list[str] = []
    for rel, mod in state.modules.items():
        current = _spec_is_current(graph, legacy_dir, rel)
        if mod.status == ModuleStatus.SPEC_READY and current:
            continue
        if mod.status in (ModuleStatus.ANALYZED, ModuleStatus.SPEC_READY):
            todo.append(rel)
    return _dependency_order(graph, todo)


def _spec_is_current(graph: CodeGraph, legacy_dir: Path, rel: str) -> bool:
    meta = graph.file_meta(rel)
    header = read_header(spec_path(legacy_dir, rel))
    return bool(meta and header and header.get("source_sha256") == meta["sha256"])


# ---------------------------------------------------------------------------
# Context
# ---------------------------------------------------------------------------


def _section(text: str, name: str) -> str:
    """Body of the '## <name>' section of a spec ('' if absent)."""
    body = _strip_header(text)
    matches = list(_SECTION_RE.finditer(body))
    for i, m in enumerate(matches):
        if m.group(1).strip().lower() == name.lower():
            end = matches[i + 1].start() if i + 1 < len(matches) else len(body)
            return body[m.end() : end].strip()
    return ""


def build_context(
    graph: CodeGraph, state: MigrationState, legacy_dir: Path, relative_path: str
) -> dict[str, Any]:
    """Everything an LLM needs to write the spec for one module."""
    mod = state.modules.get(relative_path)
    meta = graph.file_meta(relative_path)
    if mod is None or meta is None:
        raise KeyError(f"Unknown module: {relative_path}")

    symbols = graph.symbol_details(relative_path)
    for s in symbols:
        s["calls"] = graph.callees_of(relative_path, s["qualname"])
        s["called_by"] = graph.callers_of(relative_path, s["qualname"])

    imports = graph.dependencies_of(relative_path)
    dependency_specs = []
    for dep in imports:
        p = spec_path(legacy_dir, dep)
        if p.exists():
            purpose = _section(p.read_text(encoding="utf-8"), "Purpose")
            dependency_specs.append(
                {"module": dep, "purpose": purpose[:MAX_DEP_PURPOSE_CHARS]}
            )

    root = source_root(state, legacy_dir.parent)
    target = (root / relative_path).resolve()
    if not target.is_relative_to(root) or not target.is_file():
        raise FileNotFoundError(f"Source not found: {relative_path}")
    lines = source_lines(target)
    shown = lines[:MAX_SOURCE_LINES]
    source = "\n".join(f"L{n}: {line}" for n, line in enumerate(shown, 1))

    return {
        "module": {
            "path": relative_path,
            "language": meta["language"],
            "lines": len(lines),
            "sha256": meta["sha256"],
            "parse_error": meta["parse_error"],
            "structural_summary": mod.summary,
        },
        "context": {
            "symbols": symbols,
            "module_level_calls": graph.callees_of(relative_path),
            "imports": imports,
            "used_by": graph.dependents_of(relative_path),
            "external_imports": meta["external_imports"],
            "dependency_specs": dependency_specs,
        },
        "source": source,
        "source_truncated": len(lines) > MAX_SOURCE_LINES,
        "template": SPEC_TEMPLATE.format(path=relative_path),
        "instructions": INSTRUCTIONS,
    }


# ---------------------------------------------------------------------------
# Validation and storage
# ---------------------------------------------------------------------------


def _bullets(section: str) -> list[str]:
    return [
        ln.strip()[2:].strip()
        for ln in section.splitlines()
        if ln.strip().startswith(("- ", "* "))
    ]


def business_rules(content: str) -> list[str]:
    rules = _bullets(_section(content, "Business Rules"))
    return [r for r in rules if r.rstrip(".").lower() != "none found"]


def validate_spec(content: str, total_lines: int) -> list[str]:
    """Problems with an LLM-written spec; empty list means it is acceptable."""
    errors: list[str] = []
    if not content.strip():
        return ["Spec is empty."]
    if len(content.encode("utf-8")) > MAX_SPEC_BYTES:
        errors.append(f"Spec is larger than {MAX_SPEC_BYTES} bytes.")

    present = {m.group(1).strip().lower() for m in _SECTION_RE.finditer(content)}
    missing = [s for s in REQUIRED_SECTIONS if s.lower() not in present]
    if missing:
        errors.append("Missing sections: " + ", ".join(f"## {s}" for s in missing))

    rules_text = _section(content, "Business Rules")
    if "business rules" in present and not rules_text:
        errors.append('"## Business Rules" is empty; list rules or write "None found."')
    for rule in business_rules(content):
        if not _CITATION_RE.search(rule):
            errors.append(
                f"Business rule has no source citation (L<n>-L<m>): {rule[:80]}"
            )

    for m in _CITATION_RE.finditer(content):
        start = int(m.group(1))
        end = int(m.group(2) or start)
        if not (1 <= start <= end <= total_lines):
            errors.append(
                f"Citation {m.group(0)} is outside the file (1-{total_lines})."
            )
    return errors


def save_spec(
    graph: CodeGraph,
    state: MigrationState,
    legacy_dir: Path,
    relative_path: str,
    content: str,
) -> tuple[list[str], Path | None]:
    """Validate and store a spec. Returns (errors, path); path is None on error."""
    mod = state.modules.get(relative_path)
    meta = graph.file_meta(relative_path)
    if mod is None or meta is None:
        return [f"Unknown module: {relative_path}"], None

    content = _strip_header(content).strip() + "\n"
    errors = validate_spec(content, meta["lines"])
    if errors:
        return errors, None

    header = (
        f"<!-- legacy-alchemy: source_sha256={meta['sha256']} "
        f"written_at={datetime.now(UTC).isoformat()} author=llm -->\n"
    )
    path = spec_path(legacy_dir, relative_path)
    path.parent.mkdir(exist_ok=True)
    path.write_text(header + content, encoding="utf-8", newline="\n")

    state.set_module_status(
        relative_path,
        ModuleStatus.SPEC_READY,
        business_rules=business_rules(content),
        spec_path=str(path.relative_to(legacy_dir.parent)),
    )
    return [], path


def reconcile(graph: CodeGraph, state: MigrationState, legacy_dir: Path) -> int:
    """Restore SPEC_READY for analysed modules whose spec matches their source.

    Returns the number of modules still waiting for a spec."""
    waiting = 0
    for mod in state.modules_by_status(ModuleStatus.ANALYZED):
        path = spec_path(legacy_dir, mod.relative_path)
        if _spec_is_current(graph, legacy_dir, mod.relative_path):
            state.set_module_status(
                mod.relative_path,
                ModuleStatus.SPEC_READY,
                business_rules=business_rules(path.read_text(encoding="utf-8")),
                spec_path=str(path.relative_to(legacy_dir.parent)),
            )
        else:
            if mod.spec_path:
                state.clear_spec(mod.relative_path)
            waiting += 1
    return waiting
