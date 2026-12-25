"""The specs the workflow wrote, as every view shows them: `status`,
`spec list`, `spec show`, `spec export` and the MCP tools.

A module can have several rows in `specs` (attempts, stale versions). The
current spec of a module is its newest row; this is decided here and nowhere
else. The Markdown in `.legacy-alchemy/specs/` is output only: nothing reads
it back.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from legacy_alchemy.languages import find_languages
from legacy_alchemy.services.query import QueryService, load_query
from legacy_alchemy.store.checkpoints import latest_modules
from legacy_alchemy.store.models import SpecRow

SPECS_DIR = "specs"
#: first line of every file written here; a file without it is from the old
#: spec system and is moved to specs/old/ before it is replaced
MARKER = "<!-- legacy-alchemy spec -->"
#: the state shown for each spec status; the workflow's own progress adds
#: "needs a human" and "waiting", and a module without a spec is "missing"


def _included_only() -> frozenset[str]:
    """Languages whose files are only included by others (context, not modules)."""
    return frozenset(
        lang.id for lang in find_languages().languages.values() if lang.included_only
    )


STATES = {
    "approved": "accepted",
    "accepted": "waiting for approval",
    "draft": "in progress",
    "in_review": "in progress",
    "rejected": "rejected",
    "stale": "stale",
}
ORDER = (
    "accepted",
    "waiting for approval",
    "in progress",
    "needs a human",
    "waiting",
    "rejected",
    "stale",
    "missing",
)


def modules(graph: QueryService) -> list[str]:
    """Files that get a spec: not include-only, with at least one unit the
    index found (an unparsed JCL file or an empty `__init__.py` has none)."""
    return sorted(
        f["relative_path"]
        for f in graph.all_files()
        if f["language"] not in _included_only() and f["symbols"]
    )


def file_name(module_path: str) -> str:
    """The Markdown file of a module: the whole path, so two `util.cbl` in
    different folders do not collide."""
    return module_path.replace("/", "__").replace("\\", "__") + ".md"


@dataclass(frozen=True)
class SpecSummary:
    module_path: str
    language: str
    state: str  # one of ORDER
    spec_id: int | None
    rules: int
    #: the last review's findings, "rule: problem"
    findings: tuple[str, ...]
    #: why the workflow stopped on it, if it did
    reason: str
    #: the written Markdown file, "" when there is none
    location: str


def _finding(f: Mapping[str, Any]) -> str:
    where = f.get("rule_id") or f.get("field")
    return f"{where}: {f['problem']}" if where else str(f["problem"])


def _lines(values: Any) -> list[str]:
    return [f"- {v}" for v in values] or ["None."]


class SpecViews:
    def __init__(self, graph: QueryService, legacy_dir: Path) -> None:
        self.graph = graph
        self._store = graph.store
        self._pid = graph.project_id
        self.legacy_dir = legacy_dir
        self._progress = latest_modules(legacy_dir)

    def current(self, module_path: str) -> SpecRow | None:
        specs = self._store.specs.for_module(self._pid, module_path)
        return specs[-1] if specs else None

    def overview(self) -> list[SpecSummary]:
        """Every module with its current spec, or none."""
        out = []
        for path in modules(self.graph):
            meta = self.graph.file_meta(path) or {}
            spec = self.current(path)
            progress = self._progress.get(path, {})
            state = STATES[spec.status] if spec else "missing"
            if progress.get("status") == "needs_human":
                state = "needs a human"
            elif progress.get("status") == "waiting" and state != "accepted":
                state = "waiting"
            findings: tuple[str, ...] = ()
            if spec is not None:
                reviews = self._store.specs.reviews(spec.id)
                if reviews:
                    findings = tuple(_finding(f) for f in reviews[-1].findings)
            written = self.legacy_dir / SPECS_DIR / file_name(path)
            out.append(
                SpecSummary(
                    path,
                    str(meta.get("language", "")),
                    state,
                    spec.id if spec else None,
                    len(spec.body.get("rules", [])) if spec else 0,
                    findings,
                    str(progress.get("reason", "")),
                    str(written) if spec and written.exists() else "",
                )
            )
        return out

    def counts(self) -> dict[str, int]:
        """Modules per state, every state included."""
        counts = dict.fromkeys(ORDER, 0)
        for s in self.overview():
            counts[s.state] += 1
        return counts

    def find(self, name: str) -> str | None:
        """The module named by its path, its file name, or a file name that
        only one module has."""
        mods = modules(self.graph)
        name = name.replace("\\", "/")
        if name in mods:
            return name
        hits = [m for m in mods if name in (file_name(m), file_name(m)[:-3])]
        hits = hits or [m for m in mods if Path(m).name == name]
        return hits[0] if len(hits) == 1 else None

    def search(self, text: str, limit: int = 20) -> list[dict[str, str]]:
        """Units whose name contains *text*, then what `search_specs` finds."""
        units = [
            {"kind": u.kind, "where": u.location, "match": u.qualified_name}
            for u in self.graph.find_units(text, limit=limit)
        ]
        return (units + self.search_specs(text))[:limit]

    def search_specs(self, text: str) -> list[dict[str, str]]:
        """Current specs whose purpose or rule statements contain *text*. Case
        does not matter."""
        hits = []
        needle = text.lower()
        for path in modules(self.graph):
            spec = self.current(path)
            if spec is None:
                continue
            if needle in spec.body["purpose"].lower():
                hits.append(
                    {"kind": "spec", "where": path, "match": spec.body["purpose"]}
                )
            for r in spec.body.get("rules", []):
                if needle in r["statement"].lower():
                    where = f"{path} {r['id']}"
                    hits.append(
                        {"kind": "rule", "where": where, "match": r["statement"]}
                    )
        return hits

    def render(self, spec: SpecRow) -> str:
        """The spec as Markdown: every rule with its id, statement,
        confidence and `path:start-end` citations."""
        b = spec.body
        out = [MARKER, f"# {spec.module_path}", "", "## Purpose", "", b["purpose"]]
        out += ["", "## Responsibilities", "", *_lines(b["responsibilities"])]
        out += ["", "## Rules", ""]
        if not b.get("rules"):
            out.append("None.")
        for r in b.get("rules", []):
            cites = ", ".join(
                f"{c['path']}:{c['start_line']}-{c['end_line']}" for c in r["citations"]
            )
            out += [f"### {r['id']}: {r['title']}", "", r["statement"], ""]
            out += [f"Confidence: {r['confidence']}. Source: {cites}", ""]
        out += ["## Inputs and outputs", "", b["inputs_outputs"], ""]
        out += ["## Data access", "", *_lines(b.get("data_access", [])), ""]
        out += ["## Error handling", "", b["error_handling"], ""]
        out += ["## Migration notes", "", b["migration_notes"], ""]
        out += ["## Open questions", "", *_lines(b.get("open_questions", []))]
        return "\n".join(out) + "\n"

    def write(self, module_path: str, folder: Path | None = None) -> Path:
        """Write the current spec of *module_path* as Markdown into *folder*
        (default: .legacy-alchemy/specs/). A file there from the old spec
        system is moved to old/ first, never deleted."""
        spec = self.current(module_path)
        if spec is None:
            raise LookupError(f"no spec for {module_path}")
        folder = folder or self.legacy_dir / SPECS_DIR
        target = folder / file_name(module_path)
        folder.mkdir(parents=True, exist_ok=True)
        if target.exists():
            head = target.read_text(encoding="utf-8").split("\n", 1)[0]
            if head != MARKER:
                (folder / "old").mkdir(exist_ok=True)
                target.replace(folder / "old" / target.name)
        target.write_text(self.render(spec), encoding="utf-8", newline="\n")
        return target


@contextmanager
def open_specs(legacy_dir: Path) -> Iterator[SpecViews]:
    """The specs of the project in *legacy_dir*; raises NoIndex before
    `analyze`."""
    graph = load_query(legacy_dir)
    try:
        yield SpecViews(graph, legacy_dir)
    finally:
        graph.close()


def write_approved(legacy_dir: Path, module_paths: list[str]) -> list[str]:
    """Write the Markdown of approved specs. Returns one message per file
    that could not be written; the approval holds either way."""
    errors: list[str] = []
    with open_specs(legacy_dir) as views:
        for m in module_paths:
            try:
                views.write(m)
            except OSError as exc:
                errors.append(f"{m}: {exc}")
    return errors
