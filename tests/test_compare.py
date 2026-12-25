"""scripts/compare.py. The real `claude` is never started here."""

from __future__ import annotations

import csv
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).parents[1]
STAND_IN = (sys.executable, str(ROOT / "tests/workflow/stand_in_claude.py"))


def _load(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    path = ROOT / "scripts" / "compare.py"
    spec = importlib.util.spec_from_file_location("compare", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "compare", module)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def compare(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    """The script with a small sample of its own, and nothing to download."""
    module = _load(monkeypatch)
    upstream = tmp_path / "upstream"
    (upstream / "app").mkdir(parents=True)
    (upstream / "app/PAY.cbl").write_text("one\ntwo\nthree\n", encoding="utf-8")
    (upstream / "app/BOOK.cpy").write_text("LIMIT 9(5).\n", encoding="utf-8")
    monkeypatch.setattr(module, "fetch", lambda project, cache: upstream)
    change = ("BOOK.cpy", "9(5)", "9(7)")
    sample = module.Sample("carddemo", "app", ("PAY.cbl",), ("BOOK.cpy",), change)
    monkeypatch.setattr(module, "SAMPLES", {"small": sample})
    here = tmp_path / "comparison"
    here.mkdir()
    (here / "prompt-a.md").write_text("Specs for:\n{programs}\n", encoding="utf-8")
    monkeypatch.setattr(module, "HERE", here)
    write_key(module, checked_by="A person")
    return module


def write_key(module: Any, checked_by: str) -> None:
    (module.HERE / "key-small.csv").write_text(
        "id,file,first_line,last_line,rule,checked_by,comment\n"
        f"C01,PAY.cbl,2,3,Pay twice.,{checked_by},\n",
        encoding="utf-8",
    )


def arguments(tmp_path: Path, *more: str) -> list[str]:
    folders = ["--results", str(tmp_path / "results"), "--cache", str(tmp_path)]
    return ["run", "--model", "some-model", *folders, *more]


def run(module: Any, argv: list[str]) -> int:
    """`main`, with the stand-in instead of `claude`."""
    original = module.run
    module.run = lambda args: original(args, STAND_IN)
    try:
        return int(module.main(argv))
    finally:
        module.run = original


SPEC = {
    "purpose": "Pays.",
    "rules": [
        {
            "id": "BR-PAY-001",
            "title": "Pay twice",
            "statement": "It pays twice.",
            "citations": [{"path": "PAY.cbl", "start_line": 2, "end_line": 2}],
            "confidence": "high",
        }
    ],
    "open_questions": ["Why twice?"],
}


def test_nothing_starts_without_yes(
    compare: Any, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(compare, arguments(tmp_path, "--limit-usd", "5")) == 0
    out = capsys.readouterr().out
    assert "9 runs" in out and "$45.00 in all" in out and "Nothing was started" in out
    assert not (tmp_path / "comparison" / "small-a-1").exists()
    assert not (tmp_path / "results").exists()


def test_nothing_starts_while_a_rule_of_the_key_is_unchecked(
    compare: Any, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_key(compare, checked_by="")
    assert run(compare, arguments(tmp_path, "--yes")) == 1
    assert "C01" in capsys.readouterr().out
    assert not (tmp_path / "results").exists()


def test_a_run_keeps_its_rules_usage_and_limit(
    compare: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = tmp_path / "log.json"
    monkeypatch.setenv("STAND_IN_LOG", str(log))
    monkeypatch.setenv("STAND_IN_OUTPUT", json.dumps({"specs": [SPEC]}))
    argv = arguments(tmp_path, "--tool", "a", "--runs", "1", "--limit-usd", "3")
    assert run(compare, [*argv, "--yes"]) == 0
    seen = json.loads(log.read_text(encoding="utf-8"))
    options = seen["argv"]
    assert options[options.index("--max-budget-usd") + 1] == "3.00"
    assert options[options.index("--model") + 1] == "some-model"
    assert not [o for o in options if "dangerously" in o or "bypass" in o]
    assert "- `PAY.cbl`" in seen["stdin"]
    folder = tmp_path / "comparison/small-a-1/legacy/small"
    assert Path(seen["cwd"]).resolve() == folder.resolve()
    assert (folder / "BOOK.cpy").exists()

    path = tmp_path / "results" / "small-a-1.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["error"] == "" and data["cost_usd"] == 0.0123
    assert data["rules"] == [
        {"text": "Pay twice: It pays twice.", "citations": [["PAY.cbl", 2, 2]]}
    ]
    assert data["warnings"] == ["Why twice?"]

    # a second start does not pay for the same run again
    log.unlink()
    assert run(compare, [*argv, "--yes"]) == 0
    assert not log.exists()


def test_a_failed_run_is_kept_as_a_failure(
    compare: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STAND_IN_MODE", "exit_result")
    argv = arguments(tmp_path, "--tool", "a", "--runs", "1", "--yes")
    assert run(compare, argv) == 1
    path = tmp_path / "results" / "small-a-1.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert "exit code 3" in data["error"] and data["rules"] == []


def test_a_changed_copybook_goes_into_the_folder_of_the_first_run(
    compare: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STAND_IN_OUTPUT", json.dumps({"specs": [SPEC]}))
    argv = arguments(tmp_path, "--tool", "a", "--yes")
    assert run(compare, [*argv, "--runs", "1"]) == 0
    log = tmp_path / "log.json"
    monkeypatch.setenv("STAND_IN_LOG", str(log))
    assert run(compare, [*argv, "--changed"]) == 0
    work = tmp_path / "comparison"
    book = "legacy/small/BOOK.cpy"
    assert "9(7)" in (work / "small-a-1" / book).read_text(encoding="utf-8")
    assert "9(5)" in (work / "small-a-changed" / book).read_text(encoding="utf-8")
    assert (work / "small-a-1/legacy/small/specs.json").exists()
    assert "`BOOK.cpy` changed" in json.loads(log.read_text("utf-8"))["stdin"]


def test_tokens_of_subagents_are_counted(compare: Any) -> None:
    one = {"inputTokens": 100, "outputTokens": 40, "cacheReadInputTokens": 5}
    printed = {
        "usage": {"input_tokens": 1, "output_tokens": 1},  # the main agent only
        "modelUsage": {"big": one, "small": one},
        "total_cost_usd": 0.5,
        "session_id": "s1",
    }
    answer = compare.read_answer(json.dumps(printed))
    assert answer.usage == compare.Usage(210, 80, 0.5, "big+small")
    assert (answer.session, answer.error) == ("s1", "")
    assert compare.read_answer("{}").usage == compare.Usage()  # unknown, not 0
    assert compare.read_answer("Not logged in").error


CARDS = """# Business rules

## Calculation

### RULE-001: Interest
**Category:** Calculation
**Priority:** P0
**Source:** `cbl/PAY.cbl:2-3`
**Plain English:** Interest is paid monthly.
**Specification:**
  Given a balance
  When  the month ends
  Then  balance * rate / 1200
**Suspected defect:** Not rounded.
**Confidence:** High

### RULE-002: Limit
**Category:** Policy
**Source:** `cbl/PAY.cbl:1`
**Plain English:** There is a limit.
**Specification:**
  Given a limit
**Confidence:** Medium

## Rules requiring SME confirmation

- **RULE-002** (Medium): Is the limit right?
"""


def test_the_plugins_cards_are_read(compare: Any) -> None:
    rules, warnings = compare.read_cards(CARDS)
    assert [r["citations"] for r in rules] == [
        [["cbl/PAY.cbl", 2, 3]],
        [["cbl/PAY.cbl", 1, 1]],
    ]
    assert rules[0]["text"] == (
        "Interest: Interest is paid monthly. Given a balance When the month ends "
        "Then balance * rate / 1200 Suspected defect: Not rounded."
    )
    assert "SME" not in rules[1]["text"]
    assert warnings == ["**RULE-002** (Medium): Is the limit right?"]


ASKS_FIRST = """
import json, sys
from pathlib import Path
prompt, argv = sys.stdin.read(), sys.argv[1:]
with open("prompts.txt", "a", encoding="utf-8") as file:
    file.write(prompt + "\\n")
if prompt.startswith("Approved"):
    assert argv[argv.index("--resume") + 1] == "asked"
    Path("analysis/small").mkdir(parents=True)
    Path("analysis/small/BUSINESS_RULES.md").write_text(CARDS, encoding="utf-8")
session = "asked" if "extract-rules" in prompt else "another"
cost = 0.7 if prompt.startswith("Approved") else 0.5  # the whole session's
print(json.dumps({"result": "done", "session_id": session, "total_cost_usd": cost}))
"""


def test_the_plugin_gets_the_approval_it_asks_for(compare: Any, tmp_path: Path) -> None:
    program = tmp_path / "asks_first.py"
    program.write_text(f"CARDS = {CARDS!r}\n{ASKS_FIRST}", encoding="utf-8")
    command = (sys.executable, str(program))
    settings = compare.Settings("some-model", 2.0, 30.0, tmp_path, command)
    job = compare.Job("small", "b", "1")
    result = compare.plugin(settings, job, compare.prepare(job, tmp_path))
    assert result.error == "" and len(result.rules) == 2
    assert [u.cost_usd for u in result.usage] == [0.5, 0.7]
    prompts = tmp_path / "comparison/small-b-1/prompts.txt"
    asked = prompts.read_text(encoding="utf-8").splitlines()
    assert ["map" in asked[0], "extract-rules" in asked[1]] == [True, True]
    assert asked[2] == compare.APPROVAL

    # the limit is for the whole run, not for each call
    settings.limit_usd = 1.0
    job = compare.Job("small", "b", "2")
    result = compare.plugin(settings, job, compare.prepare(job, tmp_path))
    assert "limit was reached" in result.error and len(result.usage) == 2


def test_the_sheets_do_not_name_the_tool(compare: Any, tmp_path: Path) -> None:
    results = tmp_path / "results"
    results.mkdir()
    for tool in "abc":
        rules = [
            {"text": f"rule {n}", "citations": [["app/PAY.cbl", n, n]]}
            for n in range(1, 4)
        ]
        data = {"sample": "small", "tool": tool, "run": "1", "rules": rules}
        path = results / f"small-{tool}-1.json"
        path.write_text(json.dumps({**data, "warnings": ["a gap"]}), encoding="utf-8")
    out = tmp_path / "sheets"
    argv = ["sheets", "--results", str(results), "--out", str(out)]
    argv += ["--cache", str(tmp_path)]
    assert compare.main(argv) == 0
    codes = json.loads((out / "codes.json").read_text(encoding="utf-8"))
    assert sorted(codes.values()) == ["small-a-1", "small-b-1", "small-c-1"]

    def rows(name: str) -> list[dict[str, str]]:
        with (out / name).open(encoding="utf-8-sig", newline="") as file:
            return list(csv.DictReader(file))

    # the key's rule is in lines 2 to 3; rule 1 cites line 1
    assert [r["look at"] for r in rows("found-small.csv")] == ["2 3"] * 3
    cited = rows("citations-small.csv")
    assert len(cited) == 9
    assert {(r["cited"], r["source"]) for r in cited} == {
        ("PAY.cbl:1-1", "one"),
        ("PAY.cbl:2-2", "two"),
        ("PAY.cbl:3-3", "three"),
    }
    for path in out.glob("*"):
        if path.name != "codes.json":
            assert "small-a" not in path.read_text(encoding="utf-8")
    assert "a gap" in (out / "R01.md").read_text(encoding="utf-8")
    # judgements are never overwritten
    assert compare.main(argv) == 1


@pytest.mark.parametrize("sample", ["cobol", "powerbuilder"])
def test_the_answer_keys_can_be_read(
    sample: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    module = _load(monkeypatch)
    rows = module.key(sample)
    assert len({r["id"] for r in rows}) == len(rows) > 0
    files = {Path(p).name for p in module.SAMPLES[sample].programs}
    assert {r["file"] for r in rows} == files  # every program has a rule
    for row in rows:
        assert 1 <= int(row["first_line"]) <= int(row["last_line"]), row["id"]
        assert row["rule"].strip(), row["id"]
