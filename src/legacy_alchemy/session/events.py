"""What the session says. A screen shows these and the workflow's events."""

from __future__ import annotations

from dataclasses import dataclass

from legacy_alchemy.workflow import events as ev


@dataclass(frozen=True)
class Text:
    """Markdown. Names and agents' words in it are untrusted."""

    markdown: str


@dataclass(frozen=True)
class Table:
    title: str
    columns: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]


@dataclass(frozen=True)
class Problem:
    """What went wrong and what to do next."""

    message: str


@dataclass(frozen=True)
class ConfirmNeeded:
    """Nothing happens until the next line is `yes`. Any other line but an
    empty one withdraws the question."""

    question: str
    #: what starting agents can take; 0 when no agent is started
    modules: int = 0
    max_calls: int = 0


@dataclass(frozen=True)
class Busy:
    what: str


@dataclass(frozen=True)
class Idle:
    pass


def count(n: int, noun: str) -> str:
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


def describe(event: object) -> str:
    """A workflow event as one line, "" when it needs none."""
    line = ""
    if isinstance(event, ev.RunStarted):
        line = f"{event.modules} modules, {event.done} already done"
    elif isinstance(event, ev.WaveStarted):
        noun = "module" if event.modules == 1 else "modules"
        line = f"Wave {event.number} of {event.of}: {event.modules} {noun}"
    elif isinstance(event, ev.AgentStarted):
        line = f"  ● {event.module}  {event.role.capitalize()}"
    elif isinstance(event, ev.OutputRejected):
        why = event.errors[0].splitlines()[0] if event.errors else "no reason given"
        line = f"  ✗ {event.module}  {event.role.capitalize()} output rejected: {why}"
    elif isinstance(event, ev.ReviewDone) and event.verdict == "reject":
        line = f"  ✗ {event.module}  rejected: {'; '.join(event.findings)}"
    elif isinstance(event, ev.ModuleDone):
        sign, word = {
            "accepted": ("✓", "accepted"),
            "needs_human": ("◆", "needs you"),
            "waiting": ("○", "waiting"),
        }[event.status]
        line = f"  {sign} {event.module}  {word}"
        line += f": {event.reason}" if event.reason else ""
    return line
