"""Compare three ways to get business rules out of legacy code.

    python scripts/compare.py run --model MODEL [--tool a] [--limit-usd 30] [--yes]
    python scripts/compare.py sheets

docs/COMPARISON.md explains the method. `run` starts real agents, which cost
money: without --yes it only shows what it would start. It also refuses to
start while a rule of the answer key has not been checked by a person. A run
that already has a result is not repeated.

`sheets` turns the results into tables for a person to judge. They name the
runs by codes, not by tool. codes.json says which code is which.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import random
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from large_codebases import PROJECTS, Project, default_cache, fetch

from legacy_alchemy.contracts.specs import AnalystContent
from legacy_alchemy.services.coverage import coverage
from legacy_alchemy.services.specs import open_specs
from legacy_alchemy.workflow.runners import Usage, _kill_tree

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "benchmarks" / "comparison"
PLUGIN = Project(
    "claude-plugins-official",
    "https://github.com/anthropics/claude-plugins-official.git",
    "c9308d8f85c0dd11919e9c9620743e5246980241",  # code-modernization 1.2.0
    "",
)
TOOLS = {
    "a": "Claude Code with one prompt",
    "b": "Claude Code with the code-modernization plugin",
    "c": "Legacy Alchemy",
}
#: Legacy Alchemy limits one call, so a run's limit is divided by its calls:
#: an Analyst and a Reviewer for each program, and each of them once more.
CALLS_PER_PROGRAM = 4
SAMPLE_SIZE = 30
#: The plugin starts nothing without a person's approval when it expects many
#: agents, and leaves out files whose extension it does not know. Its README and
#: its messages say to answer both by resuming the session.
APPROVAL = (
    "Approved: run at Standard depth, every shard, stopping at the highest number "
    "of agents of your estimate. Source files that were left out because of their "
    "extension all hold logic: add them to the shard list."
)


@dataclass(frozen=True)
class Sample:
    project: str
    folder: str
    programs: tuple[str, ...]
    includes: tuple[str, ...] = ()
    #: (file, old text, new text) of the change in one shared copybook
    change: tuple[str, str, str] | None = None


SAMPLES = {
    "cobol": Sample(
        "carddemo",
        "app",
        tuple(
            f"cbl/{name}.cbl"
            for name in ("CBTRN02C", "CBACT04C", "CBTRN03C", "COTRN02C", "CSUTLDTC")
        ),
        (
            *(
                f"cpy/{name}.cpy"
                for name in (
                    *("COCOM01Y", "COTTL01Y", "CSDAT01Y", "CSMSG01Y", "CVACT01Y"),
                    *("CVACT03Y", "CVTRA01Y", "CVTRA02Y", "CVTRA03Y", "CVTRA04Y"),
                    *("CVTRA05Y", "CVTRA06Y", "CVTRA07Y"),
                )
            ),
            "cpy-bms/COTRN02.CPY",
        ),
        (
            "cpy/CVACT01Y.cpy",
            "ACCT-CREDIT-LIMIT                 PIC S9(10)V99.",
            "ACCT-CREDIT-LIMIT                 PIC S9(10).",
        ),
    ),
    "powerbuilder": Sample(
        "pfc-2025",
        "demoapp/peat.pbl",
        ("w_s_projectlist.srw", "w_r_projectwizard.srw", "n_cst_peat.sru"),
    ),
}


@dataclass(frozen=True)
class Job:
    sample: str
    tool: str
    run: str  # "1", "2", "3", or "changed" (after a copybook changed)

    @property
    def name(self) -> str:
        return f"{self.sample}-{self.tool}-{self.run}"


def key(sample: str) -> list[dict[str, str]]:
    path = HERE / f"key-{sample}.csv"
    with path.open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


# ---------------------------------------------------------------------------
# The three tools
# ---------------------------------------------------------------------------


@dataclass
class Settings:
    model: str
    limit_usd: float
    timeout_s: float
    cache: Path
    command: tuple[str, ...] = ("claude",)


@dataclass
class Result:
    rules: list[dict[str, Any]]
    #: what the tool itself says it does not know or did not cover
    warnings: list[str]
    usage: list[Usage]
    error: str = ""


@dataclass
class Answer:
    content: Any = None
    usage: Usage = Usage()
    session: str = ""
    error: str = ""


def read_answer(printed: str) -> Answer:
    """What `claude --print --output-format json` printed. Its `usage` counts the
    main agent only; `modelUsage` counts the subagents too, as the cost does."""
    try:
        data = json.loads(printed)
    except json.JSONDecodeError:
        return Answer(error=f"no JSON result: {printed.strip()[:200]!r}")
    models = data.get("modelUsage") or {}

    def tokens(*fields: str) -> int | None:
        return sum(m.get(f, 0) for m in models.values() for f in fields) or None

    usage = Usage(
        tokens("inputTokens", "cacheReadInputTokens", "cacheCreationInputTokens"),
        tokens("outputTokens"),
        data.get("total_cost_usd"),
        "+".join(sorted(models)) or None,
    )
    failed = data.get("is_error") or data.get("subtype", "success") != "success"
    why = data.get("result") or data.get("errors") or "it gives no reason"
    error = f"the agent failed: {why}"[:500] if failed else ""
    content = data.get("structured_output")
    return Answer(content, usage, data.get("session_id", ""), error)


def _ask(
    settings: Settings,
    folder: Path,
    prompt: str,
    options: list[str],
    limit_usd: float,
    env: dict[str, str] | None = None,
) -> Answer:
    """One call of Claude Code, without the user's settings, plugins and MCP
    servers, without the web, and with nobody to ask for permission."""
    command = [
        *(*settings.command, "--print", "--output-format", "json"),
        *("--model", settings.model, "--max-budget-usd", f"{limit_usd:.2f}"),
        *("--permission-mode", "dontAsk", "--permission-prompts", "none"),
        *("--strict-mcp-config", "--setting-sources", "project"),
        *("--disallowedTools", "WebFetch,WebSearch"),
        *options,
    ]
    # without its memory: a repeated run must not know an earlier one
    env = {**os.environ, "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1", **(env or {})}
    process = subprocess.Popen(
        command,
        cwd=folder,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        start_new_session=sys.platform != "win32",  # so that all of it can be stopped
    )
    try:
        printed, _ = process.communicate(prompt, timeout=settings.timeout_s)
    except subprocess.TimeoutExpired:
        return Answer(error=f"stopped after {settings.timeout_s:g} s")
    finally:
        _kill_tree(process)
    answer = read_answer(printed)
    if process.returncode:
        answer.error = f"exit code {process.returncode}; {answer.error}"
    return answer


def _rule(text: str, citations: Iterable[tuple[str, int, int]]) -> dict[str, Any]:
    return {"text": text, "citations": [list(c) for c in citations]}


def _rules_of(spec: Any) -> list[dict[str, Any]]:
    return [
        _rule(
            f"{r['title']}: {r['statement']}",
            ((c["path"], c["start_line"], c["end_line"]) for c in r["citations"]),
        )
        for r in spec["rules"]
    ]


def prompt_a(sample: Sample, changed: bool) -> str:
    text = (HERE / "prompt-a.md").read_text(encoding="utf-8")
    text = text.replace("{programs}", "\n".join(f"- `{p}`" for p in sample.programs))
    if changed and sample.change:
        text += (
            f"\n\nYou did this before; the result is in `specs.json`. Since then "
            f"`{sample.change[0]}` changed. Check what the change affects and "
            "return the complete, updated specs."
        )
    return text


def plain(settings: Settings, job: Job, work: Path) -> Result:
    sample = SAMPLES[job.sample]
    spec = AnalystContent.model_json_schema()
    definitions = spec.pop("$defs")
    schema = {
        "type": "object",
        "properties": {"specs": {"type": "array", "items": spec}},
        "required": ["specs"],
        "$defs": definitions,
    }
    folder = work / "legacy" / job.sample
    options = ["--json-schema", json.dumps(schema)]
    options += ["--allowedTools", "Read,Grep,Glob,Agent"]
    prompt = prompt_a(sample, job.run == "changed")
    answer = _ask(settings, folder, prompt, options, settings.limit_usd)
    if answer.error or not answer.content:
        return Result([], [], [answer.usage], answer.error or "it returned no specs")
    content = answer.content
    (folder / "specs.json").write_text(json.dumps(content, indent=2), encoding="utf-8")
    specs = content["specs"]
    return Result(
        [r for s in specs for r in _rules_of(s)],
        [q for s in specs for q in s.get("open_questions", [])],
        [answer.usage],
    )


_CARD = re.compile(r"^### RULE-\d+: *(.+)$", re.M)
_SOURCE = re.compile(r"\*\*Source:\*\* *`?([^`\s:]+):(\d+)(?:[-\u2013](\d+))?")
_FIELD = re.compile(r"\*\*(Plain English|Suspected defect):\*\* *(.+)")


def read_cards(text: str) -> tuple[list[dict[str, Any]], list[str]]:
    """(rules, warnings) of the plugin's BUSINESS_RULES.md."""
    starts = [m.start() for m in _CARD.finditer(text)]
    rules, warnings = [], []
    for start, end in zip(starts, [*starts[1:], len(text)], strict=True):
        # the last card is followed by the sections about the whole system
        card = re.split(r"^## ", text[start:end], maxsplit=1, flags=re.M)[0]
        title = _CARD.match(card)
        assert title
        fields = {m[1]: m[2].strip() for m in _FIELD.finditer(card)}
        given = re.search(
            r"\*\*Specification:\*\*\s*(.+?)(?=^\*\*|\Z)", card, re.M | re.S
        )
        words = [title[1].strip() + ":", fields.get("Plain English", "")]
        words += given[1].split() if given else []
        if defect := fields.get("Suspected defect"):
            words.append(f"Suspected defect: {defect}")
        cited = _SOURCE.search(card)
        rules.append(
            _rule(
                " ".join(w for w in words if w),
                [(cited[1], int(cited[2]), int(cited[3] or cited[2]))] if cited else [],
            )
        )
    for section in re.split(r"^## ", text, flags=re.M)[1:]:
        if re.match(r".*(confirmation|coverage|gaps)", section, re.I):
            warnings += re.findall(r"^- (.+)$", section, re.M)
    return rules, warnings


def plugin(settings: Settings, job: Job, work: Path) -> Result:
    folder = fetch(PLUGIN, settings.cache) / "plugins" / "code-modernization"
    # the plugin calls `python3`, which on Windows can open the Microsoft Store
    tools = work / "bin"
    tools.mkdir(exist_ok=True)
    python = f'#!/bin/sh\nexec "{Path(sys.executable).as_posix()}" "$@"\n'
    (tools / "python3").write_text(python, encoding="utf-8", newline="\n")
    (tools / "python3").chmod(0o755)
    env = {
        "PATH": os.pathsep.join([str(tools), os.environ.get("PATH", "")]),
        "CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS": "0",  # the plugin's README
    }
    permissions = {
        "allow": [
            *("Read(**)", "Grep", "Glob", "Agent", "Workflow", "Skill"),
            *("Edit(analysis/**)", "Bash(python3 *)"),
        ],
        "deny": ["Edit(/legacy/**)"],
    }
    options = ["--plugin-dir", str(folder)]
    options += ["--settings", json.dumps({"permissions": permissions})]
    usage: list[Usage] = []
    rules_file = work / "analysis" / job.sample / "BUSINESS_RULES.md"
    before = rules_file.stat().st_mtime_ns if rules_file.exists() else 0

    def written() -> bool:
        return rules_file.exists() and rules_file.stat().st_mtime_ns != before

    prompts = [f"/code-modernization:modernize-extract-rules {job.sample}", APPROVAL]
    if job.run != "changed":
        prompts.insert(0, f"/code-modernization:modernize-map {job.sample}")
    session = ""
    for prompt in prompts:
        if prompt == APPROVAL and written():
            break  # it did not have to ask
        left = settings.limit_usd - sum(u.cost_usd or 0 for u in usage)
        if left < 0.01:
            return Result([], [], usage, f"the limit was reached before: {prompt}")
        resume = ["--resume", session] if prompt == APPROVAL else []
        answer = _ask(settings, work, prompt, [*options, *resume], left, env)
        if resume:
            usage.pop()  # a resumed session reports its earlier part again
        usage.append(answer.usage)
        session = answer.session
        if answer.error:
            return Result([], [], usage, f"{prompt}: {answer.error}")
    if not written():
        return Result([], [], usage, "no new BUSINESS_RULES.md was written")
    rules, warnings = read_cards(rules_file.read_text(encoding="utf-8"))
    return Result(rules, warnings, usage)


def legacy_alchemy(settings: Settings, job: Job, work: Path) -> Result:
    def cli(*args: str) -> None:
        code = "from legacy_alchemy.cli import main; main()"
        subprocess.run([sys.executable, "-c", code, *args], cwd=work, check=True)

    calls = CALLS_PER_PROGRAM * len(SAMPLES[job.sample].programs)
    if job.run == "changed":
        cli("approve", "--author", "comparison", "--reason", "to test a change")
    else:
        cli("init")
        cli("index", f"legacy/{job.sample}")
    error = ""
    with open_specs(work / ".legacy-alchemy") as views:
        store, project = views.graph.store, views.graph.project_id
        before = {c.id for c in store.specs.costs(project)}
    try:
        cli(
            *("run", "--yes", "--model", settings.model),
            *("--max-calls", str(calls)),
            *("--max-budget-usd", f"{settings.limit_usd / calls:.2f}"),
        )
    except subprocess.CalledProcessError as exc:
        error = f"legacy-alchemy run ended with exit code {exc.returncode}"
    rules, warnings, missing = [], [], 0
    with open_specs(work / ".legacy-alchemy") as views:
        store, project = views.graph.store, views.graph.project_id
        for summary in views.overview():
            spec = views.current(summary.module_path)
            if spec is None or spec.status not in ("accepted", "approved"):
                missing += 1
                why = summary.reason or "not finished"
                warnings.append(f"no accepted spec for {summary.module_path}: {why}")
                continue
            rules += _rules_of(spec.body)
            warnings += spec.body["open_questions"]
        for module in coverage(views):
            for part in module.uncited:
                does = "; ".join(part.does) or "nothing known"
                warnings.append(f"no rule cites {part.name} in {part.path}: {does}")
        costs = [c for c in store.specs.costs(project) if c.id not in before]
    if missing and len(costs) >= calls:
        error = f"stopped at its limit of {calls} calls, {missing} specs are missing"
    usage = [Usage(c.input_tokens, c.output_tokens, c.cost_usd, c.model) for c in costs]
    return Result(rules, warnings, usage, error)


RUN = {"a": plain, "b": plugin, "c": legacy_alchemy}


# ---------------------------------------------------------------------------
# run
# ---------------------------------------------------------------------------


def prepare(job: Job, cache: Path) -> Path:
    """The folder the tool works in: a copy of the sample. After a change it is
    the folder of the first run, of which a copy is kept: Legacy Alchemy knows a
    project by its path, so its specs are not found in the copy."""
    sample = SAMPLES[job.sample]
    folder = cache / "comparison" / job.name
    if folder.exists():
        raise SystemExit(
            f"{folder} is left from a run without a result. For a first, second or "
            "third run, delete it to try again. For a changed copybook it is the "
            f"first run as it was: rename it to {job.sample}-{job.tool}-1."
        )
    if job.run == "changed":
        assert sample.change
        first = folder.with_name(f"{job.sample}-{job.tool}-1")
        if not first.exists():
            raise SystemExit(f"{job.name} needs the folder of the first run: {first}")
        shutil.copytree(first, folder)
        name, old, new = sample.change
        path = first / "legacy" / job.sample / name
        text = path.read_bytes()
        if text.count(old.encode()) != 1:
            raise SystemExit(f"{path} does not hold the text to change")
        path.write_bytes(text.replace(old.encode(), new.encode()))
        return first
    source = fetch(PROJECTS[sample.project], cache) / sample.folder
    for file in (*sample.programs, *sample.includes):
        target = folder / "legacy" / job.sample / file
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / file, target)
    return folder


def _total(values: Iterable[float | None]) -> float | None:
    """None when one of them was not reported: a sum without it is wrong."""
    known = list(values)
    return None if None in known or not known else sum(v or 0 for v in known)


def _version(*command: str) -> str:
    done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    return done.stdout.strip() or "unknown"


def start(job: Job, settings: Settings, results: Path) -> dict[str, Any]:
    work = prepare(job, settings.cache)
    versions = {
        "claude_code": _version(*settings.command, "--version"),
        "legacy_alchemy": _version("git", "rev-parse", "HEAD"),
        "plugin": PLUGIN.commit if job.tool == "b" else None,
    }
    began = time.monotonic()
    result = RUN[job.tool](settings, job, work)
    seconds = round(time.monotonic() - began)
    data = {
        "sample": job.sample,
        "tool": job.tool,
        "run": job.run,
        "error": result.error,
        "seconds": seconds,
        "cost_usd": _total(u.cost_usd for u in result.usage),
        "input_tokens": _total(u.input_tokens for u in result.usage),
        "output_tokens": _total(u.output_tokens for u in result.usage),
        "models": sorted({u.model or "unknown" for u in result.usage}),
        "asked_model": settings.model,
        "limit_usd": settings.limit_usd,
        **versions,
        "rules": result.rules,
        "warnings": result.warnings,
    }
    results.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, indent=1, ensure_ascii=False) + "\n"
    (results / f"{job.name}.json").write_text(text, encoding="utf-8", newline="\n")
    return data


def run(args: argparse.Namespace, command: tuple[str, ...] = ("claude",)) -> int:
    runs = ["changed"] if args.changed else [str(n + 1) for n in range(args.runs)]
    jobs = [
        Job(sample, tool, n)
        # one run of every tool before the second of any: a stop after some
        # time still leaves a fair comparison
        for n in runs
        for sample in args.sample or SAMPLES
        for tool in args.tool or TOOLS
        if n != "changed" or SAMPLES[sample].change
    ]
    done = [j for j in jobs if (args.results / f"{j.name}.json").exists()]
    todo = [j for j in jobs if j not in done]
    for job in todo:
        print(f"  {job.name:26} {TOOLS[job.tool]}")
    print(
        f"{len(todo)} runs, {len(done)} have a result already. At most "
        f"${args.limit_usd:.2f} each, ${args.limit_usd * len(todo):.2f} in all. "
        "Claude Code checks the limit after each answer, so a run can go a "
        "little over it."
    )
    if not args.yes:
        print("Nothing was started. Add --yes to start.")
        return 0
    unchecked = [
        row["id"]
        for sample in dict.fromkeys(j.sample for j in todo)
        for row in key(sample)
        if not row["checked_by"].strip()
    ]
    if unchecked:
        print(
            f"Nothing was started: {len(unchecked)} rules of the answer key have no "
            f"name under checked_by ({', '.join(unchecked[:5])}, ...)."
        )
        return 1
    settings = Settings(
        args.model, args.limit_usd, args.timeout_min * 60.0, args.cache, command
    )
    failed = 0
    for job in todo:
        data = start(job, settings, args.results)
        cost = data["cost_usd"]
        print(
            f"  {job.name}: {len(data['rules'])} rules, {data['seconds']} s, "
            f"{'cost unknown' if cost is None else f'${cost:.2f}'}"
            f"{', FAILED: ' + data['error'] if data['error'] else ''}"
        )
        failed += bool(data["error"])
    return 1 if failed else 0


# ---------------------------------------------------------------------------
# sheets
# ---------------------------------------------------------------------------


def _same_file(cited: str, file: str) -> bool:
    return Path(cited.replace("\\", "/")).name.lower() == file.lower()


def suggested(row: dict[str, str], rules: list[dict[str, Any]]) -> list[int]:
    """The numbers of the rules that cite a line of this rule of the key."""
    first, last = int(row["first_line"]), int(row["last_line"])
    return [
        n
        for n, rule in enumerate(rules, 1)
        if any(
            _same_file(path, row["file"]) and start <= last and end >= first
            for path, start, end in rule["citations"]
        )
    ]


def _cited_lines(sample: Sample, cache: Path, citation: list[Any]) -> str:
    path, start, end = citation
    folder = fetch(PROJECTS[sample.project], cache) / sample.folder
    for file in (*sample.programs, *sample.includes):
        if _same_file(path, Path(file).name):
            text = (folder / file).read_text(encoding="utf-8-sig", errors="replace")
            lines = text.splitlines()[start - 1 : end]
            return "\n".join(line.rstrip() for line in lines) or "(no such lines)"
    return "(no such file in the sample)"


def _write(path: Path, header: list[str], rows: Iterator[list[Any]]) -> None:
    # with a byte order mark, or Excel misreads accented letters
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(header)
        writer.writerows(rows)


def sheets(args: argparse.Namespace) -> int:
    if args.out.exists():
        print(f"{args.out} exists and may hold judgements. Move it away first.")
        return 1
    found = [
        json.loads(p.read_text(encoding="utf-8")) for p in args.results.glob("*.json")
    ]
    found = [r for r in found if r["run"] != "changed"]
    if not found:
        print(f"No results in {args.results}.")
        return 1
    dice = random.Random(9)  # the same sheets every time
    found.sort(key=lambda r: (r["sample"], r["tool"], r["run"]))
    dice.shuffle(found)
    args.out.mkdir(parents=True)
    codes = {}
    for n, result in enumerate(found):
        code = f"R{n + 1:02d}"
        codes[code] = f"{result['sample']}-{result['tool']}-{result['run']}"
        lines = [f"# {code}: {result['sample']}", "", "## Rules", ""]
        for number, rule in enumerate(result["rules"], 1):
            cited = ", ".join(
                f"{Path(p).name}:{a}-{b}" for p, a, b in rule["citations"]
            )
            lines.append(f"{number}. {rule['text']} ({cited or 'no citation'})")
        lines += ["", "## Open questions and gaps", ""]
        lines += [f"- {w}" for w in result["warnings"]] or ["None."]
        text = "\n".join(lines) + "\n"
        (args.out / f"{code}.md").write_text(text, encoding="utf-8")
    coded = list(zip(codes, found, strict=True))
    for name, sample in SAMPLES.items():
        runs = [(c, r) for c, r in coded if r["sample"] == name]
        if not runs:
            continue
        _write(
            args.out / f"found-{name}.csv",
            ["key", "rule", "run", "look at", "found (yes/no)", "warned (yes/no)"],
            (
                [row["id"], row["rule"], c, " ".join(map(str, near)), "", ""]
                for row in key(name)
                for c, r in runs
                for near in [suggested(row, r["rules"])]
            ),
        )
        picked = []
        for tool in TOOLS:
            of_tool = [
                (c, n, rule["text"], citation)
                for c, r in runs
                if r["tool"] == tool
                for n, rule in enumerate(r["rules"], 1)
                for citation in rule["citations"] or [None]
            ]
            picked += dice.sample(of_tool, min(SAMPLE_SIZE, len(of_tool)))
        dice.shuffle(picked)
        _write(
            args.out / f"citations-{name}.csv",
            [
                *("run", "number", "rule", "cited", "source"),
                *("lines support it (yes/no)", "rule is wrong (yes/no)"),
            ],
            (
                [
                    *(c, n, text),
                    f"{Path(cited[0]).name}:{cited[1]}-{cited[2]}" if cited else "",
                    _cited_lines(sample, args.cache, cited) if cited else "",
                    *("", ""),
                ]
                for c, n, text, cited in picked
            ),
        )
    text = json.dumps(codes, indent=1) + "\n"
    (args.out / "codes.json").write_text(text, encoding="utf-8")
    print(f"Written to {args.out}. Open codes.json only when everything is judged.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)
    r = commands.add_parser("run", help="show, and with --yes start, the runs")
    r.add_argument("--model", required=True, help="the same for all three")
    r.add_argument("--sample", action="append", choices=SAMPLES)
    r.add_argument("--tool", action="append", choices=TOOLS)
    r.add_argument("--runs", type=int, default=3)
    r.add_argument(
        "--changed",
        action="store_true",
        help="instead: change one copybook and let each tool update its first run",
    )
    r.add_argument("--limit-usd", type=float, default=30.0, help="for each run")
    r.add_argument("--timeout-min", type=float, default=120.0, help="for each call")
    r.add_argument("--yes", action="store_true", help="start; this costs money")
    s = commands.add_parser("sheets", help="write the tables for a person to judge")
    s.add_argument("--out", type=Path, default=HERE / "sheets")
    for p in (r, s):
        p.add_argument("--results", type=Path, default=HERE / "results")
        p.add_argument("--cache", type=Path, default=default_cache())
    args = parser.parse_args(argv)
    return run(args) if args.command == "run" else sheets(args)


if __name__ == "__main__":
    raise SystemExit(main())
