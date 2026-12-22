"""Runners: start one agent for one request (platform-v1 task 16).

A runner is the only place that knows how a coding agent's command line works:
`run(request) -> RunResult`. Our code never calls a model itself (R1.3); a
runner starts the user's own agent program, which uses the user's own
subscription or key.

Each role gets the least access it needs (R6.8): the Analyst and the Reviewer
read files and nothing else (`ROLE_TOOLS`). Usage the agent does not report
is None and shown as "unknown", never 0 (R8.3).

`FakeRunner` answers from a function, for tests and for building the workflow
without an agent. `ClaudeCodeRunner` runs Claude Code in print mode.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol

Role = Literal["analyst", "reviewer"]

#: Built-in tools each role may use. Nothing that writes files, runs commands
#: or reaches the network.
ROLE_TOOLS: Mapping[Role, tuple[str, ...]] = {
    "analyst": ("Read", "Grep", "Glob"),
    "reviewer": ("Read", "Grep", "Glob"),
}

DEFAULT_TIMEOUT_S = 600.0


class RunnerError(RuntimeError):
    """The agent did not produce a result: it failed, timed out, or printed
    something that is not a result. The workflow counts it as one failed
    attempt of the module. `usage` is what the agent reported before it
    failed; None fields were not reported."""

    def __init__(self, message: str, usage: Usage | None = None) -> None:
        super().__init__(message)
        self.usage = usage or Usage()


class RunnerTimeout(RunnerError):
    pass


class RunnerStopped(Exception):
    """`Runner.stop` was called (Ctrl+C): the call was stopped or never
    started. Not a failed attempt; the next run makes the call again."""


@dataclass(frozen=True)
class RunRequest:
    run_id: int
    role: Role
    prompt: str
    #: JSON Schema of the content the agent must return
    output_schema: Mapping[str, Any]
    #: the agent works here and may read only below it
    workdir: Path
    timeout_s: float = DEFAULT_TIMEOUT_S
    #: per call; None leaves the agent's own limit
    max_budget_usd: float | None = None

    @property
    def tools(self) -> tuple[str, ...]:
        return ROLE_TOOLS[self.role]


@dataclass(frozen=True)
class Usage:
    """What the agent reported. None: not reported (shown as "unknown")."""

    input_tokens: int | None = None
    output_tokens: int | None = None
    cost_usd: float | None = None
    model: str | None = None


@dataclass(frozen=True)
class RunResult:
    #: the agent's content, still to be validated against its contract
    output: Any
    usage: Usage = field(default_factory=Usage)


class Runner(Protocol):
    name: str

    def run(self, request: RunRequest) -> RunResult: ...

    def stop(self) -> None:
        """Stop every running call and refuse new ones (RunnerStopped)."""
        ...


# ---------------------------------------------------------------------------
# Fake
# ---------------------------------------------------------------------------


class FakeRunner:
    """Answers each request with `respond(request)`. Raising RunnerError
    stands for a failing agent. Records how many requests ran at once."""

    name = "fake"

    def __init__(
        self,
        respond: Callable[[RunRequest], Any],
        *,
        delay_s: float = 0.0,
        usage: Usage | None = None,
    ) -> None:
        self._respond = respond
        self._delay_s = delay_s
        self._usage = usage or Usage()
        self._lock = threading.Lock()
        self.active = 0
        self.max_active = 0
        self.requests: list[RunRequest] = []
        self.stopped = threading.Event()

    def stop(self) -> None:
        self.stopped.set()

    def run(self, request: RunRequest) -> RunResult:
        if self.stopped.is_set():
            raise RunnerStopped("stopped")
        with self._lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            self.requests.append(request)
        try:
            if self._delay_s:
                time.sleep(self._delay_s)
            return RunResult(self._respond(request), self._usage)
        finally:
            with self._lock:
                self.active -= 1


# ---------------------------------------------------------------------------
# Claude Code
# ---------------------------------------------------------------------------

#: Never passed: each one skips permission checks (prompt 7, R6.8).
FORBIDDEN_OPTIONS = frozenset(
    {
        "--dangerously-skip-permissions",
        "--allow-dangerously-skip-permissions",
        "bypassPermissions",
    }
)


class ClaudeCodeRunner:
    """Claude Code in print mode (`claude -p`), options as in `claude --help`
    for version 2.1.

    Least access: only the role's read tools exist (`--tools`), anything that
    would ask for permission is refused (`--permission-mode dontAsk`,
    `--permission-prompts none`), settings files, plugins, MCP servers and
    command-running tools are not loaded (`--restricted`,
    `--strict-mcp-config`), file tools stay below the working directory, and
    nothing is saved for resuming (`--no-session-persistence`). The prompt goes
    on stdin; the contract goes as `--json-schema`. The process is killed when
    the time limit passes.
    """

    name = "claude-code"

    def __init__(
        self,
        command: Sequence[str] = ("claude",),
        *,
        model: str | None = None,
        env: Mapping[str, str] | None = None,
    ) -> None:
        self.command = tuple(command)
        self.model = model
        self._env = dict(env) if env is not None else None
        self._stopped = threading.Event()
        self._live: set[subprocess.Popen[str]] = set()
        self._live_lock = threading.Lock()

    def stop(self) -> None:
        """Ctrl+C reaches only our process: the agent runs in its own process
        group, so it is stopped here, with everything it started."""
        self._stopped.set()
        with self._live_lock:
            live = list(self._live)
        for proc in live:
            _kill_tree(proc)

    def arguments(self, request: RunRequest) -> list[str]:
        tools = ",".join(request.tools)
        args = [
            *self.command,
            "--print",
            "--output-format",
            "json",
            "--json-schema",
            json.dumps(request.output_schema, separators=(",", ":")),
            "--tools",
            tools,
            "--allowedTools",
            tools,
            "--permission-mode",
            "dontAsk",
            "--permission-prompts",
            "none",
            "--restricted",
            "--strict-mcp-config",
            "--no-session-persistence",
            "--disable-slash-commands",
        ]
        if request.max_budget_usd is not None:
            args += ["--max-budget-usd", f"{request.max_budget_usd:.2f}"]
        if self.model:
            args += ["--model", self.model]
        assert not FORBIDDEN_OPTIONS & set(args), "an option that skips permissions"
        return args

    def run(self, request: RunRequest) -> RunResult:
        if self._stopped.is_set():
            raise RunnerStopped("stopped (Ctrl+C); no new agent is started")
        args = self.arguments(request)
        popen: dict[str, Any] = {}
        if sys.platform == "win32":
            popen["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            popen["start_new_session"] = True
        try:
            proc = subprocess.Popen(
                args,
                cwd=request.workdir,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=self._env,
                text=True,
                encoding="utf-8",
                errors="replace",
                **popen,
            )
        except OSError as exc:
            raise RunnerError(f"cannot start {args[0]}: {exc}") from exc
        with self._live_lock:
            self._live.add(proc)
        try:
            if self._stopped.is_set():  # stop() ran while this one started
                _kill_tree(proc)
            try:
                out, err = proc.communicate(request.prompt, timeout=request.timeout_s)
            except subprocess.TimeoutExpired as exc:
                _kill_tree(proc)
                proc.communicate()
                raise RunnerTimeout(
                    f"no result within {request.timeout_s:g} s; the agent was stopped"
                ) from exc
            except (BrokenPipeError, OSError):
                if not self._stopped.is_set():
                    raise
                proc.wait()
        finally:
            with self._live_lock:
                self._live.discard(proc)
        if self._stopped.is_set():
            raise RunnerStopped("stopped (Ctrl+C); the next run makes this call again")
        if proc.returncode != 0:
            raise RunnerError(
                f"exit code {proc.returncode}: {(err or out).strip()[:500]}",
                usage=_reported_usage(out),
            )
        return parse_result(out)


def _kill_tree(proc: subprocess.Popen[str]) -> None:
    """Stop the agent and anything it started."""
    if proc.poll() is not None:
        return
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            capture_output=True,
            check=False,
        )
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
    if proc.poll() is None:
        proc.kill()


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _usage_of(data: Mapping[str, Any]) -> Usage:
    """Usage from a result object. Input tokens add the cache fields, which
    are input too. A field it does not report stays None."""
    reported = data.get("usage")
    usage: Mapping[str, Any] = reported if isinstance(reported, dict) else {}
    parts = [
        _int(usage.get(k))
        for k in (
            "input_tokens",
            "cache_creation_input_tokens",
            "cache_read_input_tokens",
        )
    ]
    input_tokens = (
        sum(p for p in parts if p is not None) if parts[0] is not None else None
    )
    cost = data.get("total_cost_usd")
    # The result names its models only as the keys of `modelUsage` (per-model
    # totals, Agent SDK reference, SDKResultMessage); there is no top-level
    # "model". Several models (say a helper call on a smaller one) are all
    # named, sorted, joined with "+".
    per_model = data.get("modelUsage")
    names = (
        sorted(k for k in per_model if isinstance(k, str) and k)
        if isinstance(per_model, dict)
        else []
    )
    model = "+".join(names) or None
    return Usage(
        input_tokens=input_tokens,
        output_tokens=_int(usage.get("output_tokens")),
        cost_usd=float(cost) if isinstance(cost, int | float) else None,
        model=model,
    )


def _reported_usage(stdout: str) -> Usage:
    """Usage in what a failed agent printed, if it printed a result."""
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError:
        return Usage()
    return _usage_of(data) if isinstance(data, dict) else Usage()


def parse_result(stdout: str) -> RunResult:
    """Claude Code's `--output-format json` result. The content is
    `structured_output` (from `--json-schema`), else `result` read as JSON.
    Input tokens add the cache fields, which are input too. A field it does
    not report stays None."""
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise RunnerError(f"not a JSON result: {stdout.strip()[:200]!r}") from exc
    if not isinstance(data, dict):
        raise RunnerError("the result is not a JSON object")
    result = _usage_of(data)
    if data.get("is_error"):
        raise RunnerError(
            f"the agent reported an error: {str(data.get('result'))[:500]}",
            usage=result,
        )
    if "structured_output" in data and data["structured_output"] is not None:
        return RunResult(data["structured_output"], result)
    text = data.get("result")
    if isinstance(text, str):
        try:
            return RunResult(json.loads(text), result)
        except json.JSONDecodeError as exc:
            raise RunnerError("the result holds no JSON content", result) from exc
    raise RunnerError("the result holds no content", result)
