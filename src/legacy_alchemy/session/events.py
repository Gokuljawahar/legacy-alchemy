"""What the session says. A screen shows these and the workflow's events."""

from __future__ import annotations

from dataclasses import dataclass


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
