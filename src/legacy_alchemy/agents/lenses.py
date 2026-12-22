"""Lenses: checklists that `legacy-alchemy ask` prints with graph facts.

A lens is a Markdown file in `resources/agents/lenses/`. Its TOML front matter
(between `+++` lines) holds the id, label and description, the keywords used
to pick it for a question, and the graph facts to compute. Its body holds the
checks and recommendations, as bullet lists under `## Checks` and
`## Recommendations`. The 17 lenses replace the keyword-matching role agents
(platform-v1 task 14, ARCHITECTURE.md section 8); they keep their ids, so
`ask --role` and `ask --list-roles` work as before.

Nothing here calls a model. Facts are read from the index; judging them is
left to the reader, or to an Analyst or Reviewer prompt that includes the lens.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from legacy_alchemy.services.query import QueryService
from legacy_alchemy.store.progress import MigrationState

LENS_DIR = Path(__file__).resolve().parents[1] / "resources" / "agents" / "lenses"

#: Facts that come from the shape of the graph rather than a name search.
GraphFact = Literal[
    "hub_files",  # most imported files
    "isolated_files",  # files with no imports either way
    "untested_files",  # production files that no test file imports
    "largest_files",  # by line count
    "business_rules",  # rules recorded for files whose summary matches the topic
    "undocumented_files",  # files over 50 lines with no meaningful summary
]


class LensError(ValueError):
    """A lens file is malformed. Raised at load time, naming the file."""


# ---------------------------------------------------------------------------
# Partial-parse warning (moved unchanged from agents/roles/base.py)
# ---------------------------------------------------------------------------


def partial_note(reason: str) -> str:
    """The note shown next to a file that did not parse (T17 keeps this wording)."""
    return f"(partial: {reason}, symbols may be missing)"


def partial_banner(partial: Mapping[str, str]) -> list[str]:
    """Markdown lines warning that some files did not parse; empty if none."""
    if not partial:
        return []
    lines = [
        f"> ⚠ **Partial files:** {len(partial)} file(s) did not parse, so their "
        "symbols are unknown, not absent. This answer may be incomplete.",
    ]
    lines += [
        f"> - `{path}` {partial_note(why)}" for path, why in sorted(partial.items())
    ]
    lines.append("")
    return lines


# ---------------------------------------------------------------------------
# Lens files
# ---------------------------------------------------------------------------


class Fact(BaseModel):
    """One fact a lens asks for. Exactly one source: `terms` (files with a
    symbol containing one of them), `path` or `symbol` (a case-insensitive
    regular expression on file paths or symbol names), `languages`, or
    `graph`."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    label: str
    terms: tuple[str, ...] = ()
    path: str | None = None
    symbol: str | None = None
    languages: tuple[str, ...] = ()
    graph: GraphFact | None = None
    top: int | None = Field(default=None, ge=1)  # keep only the first N files
    min_fan_in: int = Field(default=1, ge=1)  # hub_files: imported by at least N
    relevant: bool = False  # list its files under "Relevant files"

    @model_validator(mode="after")
    def _one_source(self) -> Fact:
        sources = [
            bool(self.terms),
            self.path is not None,
            self.symbol is not None,
            bool(self.languages),
            self.graph is not None,
        ]
        if sum(sources) != 1:
            raise ValueError(
                f"fact {self.name!r} needs exactly one of terms, path, symbol, "
                "languages or graph"
            )
        for pattern in (self.path, self.symbol):
            if pattern is not None:
                re.compile(pattern)
        return self


class Lens(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    label: str
    description: str
    order: int  # listing order; breaks ties when routing
    keywords: tuple[str, ...]
    always: bool = False  # included in every multi-lens answer
    default: int | None = None  # used, in this order, when no keyword matches
    topic_files: Literal["symbols", "summaries"] = "symbols"
    facts: tuple[Fact, ...] = ()
    checks: tuple[str, ...] = ()
    recommendations: tuple[str, ...] = ()


def _bullets(body: str, heading: str) -> tuple[str, ...]:
    """The `- ` items under `## <heading>`, up to the next heading."""
    out: list[str] = []
    inside = False
    for line in body.splitlines():
        if line.startswith("## "):
            inside = line[3:].strip() == heading
        elif inside and line.startswith("- "):
            out.append(line[2:].strip())
    return tuple(out)


def parse_lens(text: str, name: str = "<lens>") -> Lens:
    parts = text.split("+++")
    if len(parts) < 3 or parts[0].strip():
        raise LensError(f"{name}: front matter between +++ lines is missing")
    body = "+++".join(parts[2:])
    try:
        meta = tomllib.loads(parts[1])
        return Lens(
            **meta,
            checks=_bullets(body, "Checks"),
            recommendations=_bullets(body, "Recommendations"),
        )
    except (tomllib.TOMLDecodeError, ValidationError, TypeError, re.error) as exc:
        raise LensError(f"{name}: {exc}") from exc


@cache
def load_lenses(directory: Path = LENS_DIR) -> dict[str, Lens]:
    """Lens id -> lens, in listing order."""
    lenses: list[Lens] = []
    for path in sorted(directory.glob("*.md")):
        lens = parse_lens(path.read_text(encoding="utf-8"), path.name)
        if lens.id != path.stem:
            raise LensError(f"{path.name}: id {lens.id!r} differs from the file name")
        lenses.append(lens)
    return {lens.id: lens for lens in sorted(lenses, key=lambda x: x.order)}


# ---------------------------------------------------------------------------
# Routing (moved from agents/router.py, same rules)
# ---------------------------------------------------------------------------

#: Maximum lenses per question (keeps output focused)
MAX_LENSES = 5

_STOP = frozenset(
    "how do i should we what is are the a an to for in of my our this that can "
    "could would please help me modernise modernize migrate rewrite refactor "
    "explain describe tell about with and or if when".split()
)


def _normalise(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]", " ", text.lower())


def _score(question_norm: str, keywords: Sequence[str]) -> float:
    score = 0.0
    for kw in keywords:
        kw_norm = _normalise(kw)
        if kw_norm in question_norm:  # a phrase counts double
            score += 2.0 if len(kw_norm.split()) > 1 else 1.0
    return score


def route(question: str, max_lenses: int = MAX_LENSES) -> list[str]:
    """Lens ids for *question*: the `always` lenses, then the best keyword
    scores; the `default` lenses when nothing matches."""
    lenses = load_lenses()
    always = [lens.id for lens in lenses.values() if lens.always]
    scores = [
        (lens.id, s)
        for lens in lenses.values()
        if not lens.always and (s := _score(_normalise(question), lens.keywords)) > 0
    ]
    scores.sort(key=lambda x: x[1], reverse=True)
    selected = always + [lid for lid, _ in scores[: max_lenses - len(always)]]
    if len(selected) == len(always):
        defaults = sorted(
            (lens for lens in lenses.values() if lens.default is not None),
            key=lambda x: x.default or 0,
        )
        selected += [lens.id for lens in defaults]
    return selected


def extract_topic(question: str) -> str:
    """A short topic label from the question (memory key and spec file name)."""
    words = re.sub(r"[^a-z0-9 ]", " ", question.lower()).split()
    meaningful = [w for w in words if w not in _STOP and len(w) > 2]
    topic = " ".join(meaningful[:4])
    return topic or question[:40].lower()


def describe_routing(question: str) -> str:
    lenses = load_lenses()
    labels = [lenses[lid].label for lid in route(question)]
    return f"Topic: '{extract_topic(question)}'\nAgents: {', '.join(labels)}"


# ---------------------------------------------------------------------------
# Facts
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FactResult:
    fact: Fact
    files: tuple[str, ...]
    details: tuple[str, ...] = ()  # e.g. "`a.py` (imported by 3)", or a rule


@dataclass(frozen=True)
class LensAnswer:
    lens: Lens
    topic: str
    question: str
    files: tuple[str, ...]  # relevant to the topic
    facts: tuple[FactResult, ...]

    def to_dict(self) -> dict[str, Any]:
        """The record kept in agent_memory under `<lens id>:<topic>`."""
        return {
            "role": self.lens.id,
            "role_label": self.lens.label,
            "topic": self.topic,
            "question": self.question,
            "files": list(self.files),
            "facts": {r.fact.name: len(r.files) for r in self.facts},
            "checks": list(self.lens.checks),
            "recommendations": list(self.lens.recommendations),
            "created_at": datetime.now(UTC).isoformat(),
        }

    def memory_key(self) -> str:
        safe_topic = self.topic.lower().replace(" ", "_").replace("/", "_")[:40]
        return f"{self.lens.id}:{safe_topic}"


def _unique(items: Sequence[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(items))


def _is_test(path: str) -> bool:
    low = path.lower()
    return "test" in low or "spec" in low


class _Facts:
    """Computes facts for one question; each source is read once."""

    def __init__(self, graph: QueryService, state: MigrationState) -> None:
        self.graph = graph
        self.state = state
        self._files: list[dict[str, Any]] | None = None

    def files(self) -> list[dict[str, Any]]:
        if self._files is None:
            self._files = self.graph.all_files()
        return self._files

    def touching(self, term: str) -> list[str]:
        return [r["path"] for r in self.graph.files_touching(term)]

    def summaries(self, topic: str) -> list[str]:
        return [r["relative_path"] for r in self.state.search_summaries(topic)]

    def compute(self, fact: Fact, topic: str) -> FactResult:
        details: list[str] = []
        if fact.terms:
            files = _unique([p for t in fact.terms for p in self.touching(t)])
        elif fact.path is not None:
            rx = re.compile(fact.path, re.I)
            files = tuple(
                f["relative_path"]
                for f in self.files()
                if rx.search(f["relative_path"])
            )
        elif fact.symbol is not None:
            rx = re.compile(fact.symbol, re.I)
            files = tuple(
                f["relative_path"]
                for f in self.files()
                if any(rx.search(s) for s in f["symbols"])
            )
        elif fact.languages:
            wanted = set(fact.languages)
            ranked = sorted(
                (f for f in self.files() if f["language"] in wanted),
                key=lambda f: (-int(f["lines"]), f["relative_path"]),
            )
            files = tuple(f["relative_path"] for f in ranked)
        else:
            files, details = self._graph_fact(fact, topic)
        if fact.top is not None:
            files, details = files[: fact.top], details[: fact.top]
        return FactResult(fact, files, tuple(details))

    def _graph_fact(self, fact: Fact, topic: str) -> tuple[tuple[str, ...], list[str]]:
        if fact.graph == "hub_files":
            hubs = [
                (p, n)
                for p, n in self.graph.hub_files(top_n=fact.top or 10)
                if n >= fact.min_fan_in
            ]
            return tuple(p for p, _ in hubs), [
                f"`{p}` (imported by {n})" for p, n in hubs
            ]
        if fact.graph == "largest_files":
            ranked = sorted(
                self.files(), key=lambda f: (-int(f["lines"]), f["relative_path"])
            )
            return tuple(f["relative_path"] for f in ranked), [
                f"`{f['relative_path']}` ({f['lines']} lines)" for f in ranked
            ]
        if fact.graph == "isolated_files":
            return tuple(
                p
                for f in self.files()
                if not self.graph.dependencies_of(p := f["relative_path"])
                and not self.graph.dependents_of(p)
            ), []
        if fact.graph == "untested_files":
            return tuple(
                p
                for f in self.files()
                if not _is_test(p := f["relative_path"])
                and not any(_is_test(d) for d in self.graph.dependents_of(p))
            ), []
        if fact.graph == "business_rules":
            files: list[str] = []
            rules: list[str] = []
            for path in self.summaries(topic)[:20]:
                module = self.state.modules.get(path)
                for rule in module.business_rules if module else []:
                    files.append(path)
                    rules.append(f"`{path}`: {rule}")
            return _unique(files), list(dict.fromkeys(rules))
        # undocumented_files
        out: list[str] = []
        large = sorted(
            (f for f in self.files() if int(f["lines"]) > 50),
            key=lambda f: (-int(f["lines"]), f["relative_path"]),
        )[:30]
        for f in large:
            module = self.state.modules.get(f["relative_path"])
            if module and (
                not module.summary or "none detected" in module.summary.lower()
            ):
                out.append(f["relative_path"])
        return tuple(out), []


def evaluate(lens: Lens, question: str, topic: str, facts: _Facts) -> LensAnswer:
    results = tuple(facts.compute(f, topic) for f in lens.facts)
    if lens.topic_files == "summaries":
        topic_files = facts.summaries(topic)[:20]
    else:
        topic_files = facts.touching(topic) if len(topic) > 3 else []
    relevant = [p for r in results if r.fact.relevant for p in r.files]
    return LensAnswer(
        lens, topic, question, _unique(topic_files + relevant)[:20], results
    )


# ---------------------------------------------------------------------------
# Answers
# ---------------------------------------------------------------------------


def _project_line(graph: QueryService) -> str:
    s = graph.stats()
    return (
        f"**Project:** {s['files']} files, {s['total_lines']:,} lines, "
        f"{s['dependencies']} file dependencies, {s['components']} component(s)"
    )


def _fact_line(r: FactResult) -> str:
    f = r.fact
    if f.graph == "business_rules":
        head = f"{f.label}: {len(r.details)} rule(s) in {len(r.files)} file(s)"
    else:
        head = f"{f.label}: {len(r.files)} file(s)"
    shown = list(r.details) or [f"`{p}`" for p in r.files]
    if not shown:
        return f"- {head}"
    more = f", and {len(shown) - 5} more" if len(shown) > 5 else ""
    return f"- {head}: {', '.join(shown[:5])}{more}"


def render_section(
    answer: LensAnswer, graph: QueryService, partial: Mapping[str, str]
) -> str:
    """One lens as Markdown: relevant files, graph facts, checks and
    recommendations. A file that did not parse carries the partial note."""
    lens = answer.lens
    lines = [f"## {lens.label}", ""]
    if answer.files:
        lines += ["**Relevant files**", ""]
        for p in answer.files[:15]:
            note = f" {partial_note(partial[p])}" if p in partial else ""
            lines.append(f"- `{p}`{note}")
        lines.append("")
    lines += ["**Graph facts**", "", _project_line(graph), ""]
    lines += [_fact_line(r) for r in answer.facts]
    lines.append("")
    if lens.checks:
        lines += ["**Checks**", ""] + [f"- [ ] {c}" for c in lens.checks] + [""]
    if lens.recommendations:
        lines += ["**Recommendations**", ""]
        lines += [f"- {r}" for r in lens.recommendations] + [""]
    return "\n".join(lines)


def run_lens(
    lens_id: str, question: str, graph: QueryService, state: MigrationState
) -> LensAnswer | None:
    """One lens for *question*; the answer is also kept in agent_memory.
    None for an unknown lens id."""
    lens = load_lenses().get(lens_id)
    if lens is None:
        return None
    answer = evaluate(lens, question, extract_topic(question), _Facts(graph, state))
    state.memory_set(answer.memory_key(), answer.to_dict(), agent=lens.id)
    return answer


def ask(
    question: str,
    graph: QueryService,
    state: MigrationState,
    *,
    max_lenses: int = MAX_LENSES,
    legacy_dir: Path | None = None,
) -> str:
    """The routed lenses for *question* as one Markdown answer. With
    `legacy_dir`, it is also written to `specs/<topic>.md`."""
    topic = extract_topic(question)
    facts = _Facts(graph, state)
    answers: list[LensAnswer] = []
    errors: list[str] = []
    lenses = load_lenses()
    for lens_id in route(question, max_lenses=max_lenses):
        try:
            answer = evaluate(lenses[lens_id], question, topic, facts)
        except Exception as exc:  # one broken lens must not hide the others
            errors.append(f"{lens_id}: {type(exc).__name__}: {exc}")
            continue
        state.memory_set(answer.memory_key(), answer.to_dict(), agent=lens_id)
        answers.append(answer)
    md = _render_answer(question, topic, answers, errors, graph, state.partial_files())
    if legacy_dir is not None:
        _write_spec(md, topic, legacy_dir)
    return md


def findings_for_topic(topic: str, state: MigrationState) -> list[dict[str, Any]]:
    """Lens answers kept in agent_memory for *topic*."""
    safe = topic.lower().replace(" ", "_")[:40]
    return [
        value
        for key, value in state.memory_all().items()
        if isinstance(key, str) and key.endswith(f":{safe}") and isinstance(value, dict)
    ]


def _render_answer(
    question: str,
    topic: str,
    answers: list[LensAnswer],
    errors: list[str],
    graph: QueryService,
    partial: Mapping[str, str],
) -> str:
    now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    lines = [
        f"# Legacy Alchemy Analysis: {topic.title()}",
        "",
        f"> **Question:** {question}  ",
        f"> **Generated:** {now}  ",
        f"> **Agents:** {', '.join(a.lens.label for a in answers)}",
        "",
        "---",
        "",
    ]
    lines += partial_banner(partial)
    for answer in answers:
        lines += [render_section(answer, graph, partial), "---", ""]
    if errors:
        lines += ["## Lens errors", ""] + [f"- {e}" for e in errors] + [""]
    recs = list(dict.fromkeys(r for a in answers for r in a.lens.recommendations))
    if recs:
        lines += ["## Consolidated Recommendations", ""]
        lines += [f"{i}. {rec}" for i, rec in enumerate(recs[:15], 1)] + [""]
    lines += [
        "---",
        "",
        "*Generated by Legacy Alchemy from the index and its lens checklists; "
        "no model was called. Treat it as a starting point and check it with "
        "your team.*",
    ]
    return "\n".join(lines) + "\n"


def _write_spec(md: str, topic: str, legacy_dir: Path) -> Path:
    specs_dir = legacy_dir / "specs"
    specs_dir.mkdir(exist_ok=True)
    safe = re.sub(r"[^a-z0-9]+", "-", topic.lower()).strip("-")
    path = specs_dir / f"{safe}.md"
    path.write_text(md, encoding="utf-8", newline="\n")
    return path
