"""Runners (task 16): the fake runner, and the Claude Code runner against a
stand-in program. The real `claude` is never started here."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path

import pytest

from legacy_alchemy.workflow.runners import (
    FORBIDDEN_OPTIONS,
    ClaudeCodeRunner,
    FakeRunner,
    RunnerError,
    RunnerTimeout,
    RunRequest,
)

STAND_IN = Path(__file__).with_name("stand_in_claude.py")
SCHEMA = {"type": "object", "properties": {"verdict": {"type": "string"}}}


def request(tmp_path: Path, **over: object) -> RunRequest:
    fields: dict[str, object] = {
        "run_id": 1,
        "role": "reviewer",
        "prompt": "Review this spec.\nLine two.",
        "output_schema": SCHEMA,
        "workdir": tmp_path,
        "timeout_s": 30.0,
    }
    fields.update(over)
    return RunRequest(**fields)  # type: ignore[arg-type]


def stand_in(tmp_path: Path, mode: str, **env: str) -> tuple[ClaudeCodeRunner, Path]:
    log = tmp_path / "stand_in.json"
    environ = {**os.environ, "STAND_IN_MODE": mode, "STAND_IN_LOG": str(log), **env}
    return ClaudeCodeRunner((sys.executable, str(STAND_IN)), env=environ), log


def test_the_claude_runner_asks_for_the_least_access(tmp_path: Path) -> None:
    runner, log = stand_in(tmp_path, "ok")
    runner.run(request(tmp_path, max_budget_usd=0.5))
    seen = json.loads(log.read_text(encoding="utf-8"))
    argv = seen["argv"]
    assert argv[:3] == ["--print", "--output-format", "json"]
    assert argv[argv.index("--tools") + 1] == "Read,Grep,Glob"
    assert argv[argv.index("--allowedTools") + 1] == "Read,Grep,Glob"
    assert argv[argv.index("--permission-mode") + 1] == "dontAsk"
    assert argv[argv.index("--permission-prompts") + 1] == "none"
    for flag in ("--restricted", "--strict-mcp-config", "--no-session-persistence"):
        assert flag in argv
    assert argv[argv.index("--max-budget-usd") + 1] == "0.50"
    assert json.loads(argv[argv.index("--json-schema") + 1]) == SCHEMA
    assert not FORBIDDEN_OPTIONS & set(argv)
    # the prompt goes on stdin, the agent works in the source root
    assert seen["stdin"] == "Review this spec.\nLine two."
    assert Path(seen["cwd"]).resolve() == tmp_path.resolve()


def test_the_content_and_usage_are_read(tmp_path: Path) -> None:
    runner, _ = stand_in(tmp_path, "ok", STAND_IN_OUTPUT='{"verdict": "reject"}')
    result = runner.run(request(tmp_path))
    assert result.output == {"verdict": "reject"}
    assert result.usage.input_tokens == 125  # input plus both cache fields
    assert result.usage.output_tokens == 40
    assert result.usage.cost_usd == pytest.approx(0.0123)


def test_the_model_is_the_key_of_model_usage(tmp_path: Path) -> None:
    # the documented result has no top-level "model" (the first real run
    # recorded NULL); `modelUsage` is keyed by model name
    runner, _ = stand_in(tmp_path, "ok")
    assert runner.run(request(tmp_path)).usage.model == "claude-sonnet-4-6"


def test_every_model_used_is_named(tmp_path: Path) -> None:
    both = {"claude-sonnet-4-6": {"costUSD": 0.01}, "claude-haiku-4-5": {"costUSD": 0}}
    runner, _ = stand_in(tmp_path, "ok", STAND_IN_MODEL_USAGE=json.dumps(both))
    usage = runner.run(request(tmp_path)).usage
    assert usage.model == "claude-haiku-4-5+claude-sonnet-4-6"


def test_an_error_result_names_its_model(tmp_path: Path) -> None:
    runner, _ = stand_in(tmp_path, "error")
    with pytest.raises(RunnerError) as exc:
        runner.run(request(tmp_path))
    assert exc.value.usage.model == "claude-sonnet-4-6"


def test_unreported_usage_stays_unknown(tmp_path: Path) -> None:
    runner, _ = stand_in(tmp_path, "bare")
    result = runner.run(request(tmp_path))
    assert result.output == {"verdict": "accept"}
    assert (result.usage.input_tokens, result.usage.output_tokens) == (None, None)
    assert result.usage.cost_usd is None
    assert result.usage.model is None


@pytest.mark.parametrize(
    ("mode", "message"),
    [
        ("error", "reported an error"),
        ("exit", "exit code 3"),
        ("garbage", "not a JSON result"),
    ],
)
def test_a_failing_agent_is_a_runner_error(
    tmp_path: Path, mode: str, message: str
) -> None:
    runner, _ = stand_in(tmp_path, mode)
    with pytest.raises(RunnerError, match=message):
        runner.run(request(tmp_path))


def test_usage_in_an_error_result_is_kept(tmp_path: Path) -> None:
    runner, _ = stand_in(tmp_path, "error")
    with pytest.raises(RunnerError) as exc:
        runner.run(request(tmp_path))
    assert (exc.value.usage.input_tokens, exc.value.usage.output_tokens) == (900, 10)
    assert exc.value.usage.cost_usd == pytest.approx(0.5)


def test_usage_is_kept_when_the_exit_code_is_not_zero(tmp_path: Path) -> None:
    runner, _ = stand_in(tmp_path, "exit_result")
    with pytest.raises(RunnerError, match="exit code 3") as exc:
        runner.run(request(tmp_path))
    assert exc.value.usage.output_tokens == 7
    assert exc.value.usage.input_tokens is None and exc.value.usage.cost_usd is None


def test_a_timeout_reports_no_usage(tmp_path: Path) -> None:
    runner, _ = stand_in(tmp_path, "hang")
    with pytest.raises(RunnerTimeout) as exc:
        runner.run(request(tmp_path, timeout_s=1.0))
    assert exc.value.usage.input_tokens is None and exc.value.usage.cost_usd is None


def test_the_time_limit_stops_the_agent(tmp_path: Path) -> None:
    runner, _ = stand_in(tmp_path, "hang")
    started = time.monotonic()
    with pytest.raises(RunnerTimeout, match="no result within 1 s"):
        runner.run(request(tmp_path, timeout_s=1.0))
    assert time.monotonic() - started < 20


def test_a_missing_program_is_a_runner_error(tmp_path: Path) -> None:
    runner = ClaudeCodeRunner((str(tmp_path / "no-such-claude"),))
    with pytest.raises(RunnerError, match="cannot start"):
        runner.run(request(tmp_path))


def test_the_fake_runner_counts_requests_running_at_once(tmp_path: Path) -> None:
    fake = FakeRunner(lambda r: {"verdict": "accept"}, delay_s=0.2)
    threads = [
        threading.Thread(target=fake.run, args=(request(tmp_path, run_id=i),))
        for i in range(1, 4)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert fake.max_active == 3 and fake.active == 0
    assert sorted(r.run_id for r in fake.requests) == [1, 2, 3]
