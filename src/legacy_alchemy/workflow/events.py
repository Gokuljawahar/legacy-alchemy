"""What a run reports while it works, for whoever watches it.

Events are for watching only. After a crash everything comes from the store and
the checkpoints, so nothing may depend on having received one.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from legacy_alchemy.workflow.runners import Role, Usage


@dataclass(frozen=True, kw_only=True)
class Event:
    thread: str
    at: float = field(default_factory=time.time)


@dataclass(frozen=True, kw_only=True)
class RunStarted(Event):
    """Also sent when an unfinished run goes on."""

    modules: int
    waves: int
    #: modules that need no work, because their spec is still current
    done: int


@dataclass(frozen=True, kw_only=True)
class WaveStarted(Event):
    number: int
    of: int
    modules: int


@dataclass(frozen=True, kw_only=True)
class AgentStarted(Event):
    run_id: int
    role: Role
    module: str


@dataclass(frozen=True, kw_only=True)
class AgentFinished(Event):
    """Sent after the result is committed, so a crash cannot take it back."""

    run_id: int
    role: Role
    module: str
    #: saved, accepted, rejected, invalid, stale or missing
    outcome: str
    usage: Usage
    seconds: float


@dataclass(frozen=True, kw_only=True)
class OutputRejected(Event):
    """The output did not pass our checks, or the agent failed."""

    role: Role
    module: str
    errors: tuple[str, ...]


@dataclass(frozen=True, kw_only=True)
class ReviewDone(Event):
    module: str
    verdict: str  # accept or reject
    findings: tuple[str, ...]


@dataclass(frozen=True, kw_only=True)
class ModuleDone(Event):
    module: str
    status: str  # accepted, needs_human or waiting
    reason: str


@dataclass(frozen=True, kw_only=True)
class GateReached(Event):
    """The run waits for a person."""

    accepted: tuple[str, ...]
    needs_human: tuple[str, ...]
    waiting: tuple[str, ...]


@dataclass(frozen=True, kw_only=True)
class LimitReached(Event):
    calls: int
    max_calls: int | None


@dataclass(frozen=True, kw_only=True)
class RunStopped(Event):
    """Stopped by the user. The next run makes the stopped calls again."""


#: Called from several threads at once.
OnEvent = Callable[[Event], None]


def tell(on_event: OnEvent | None, event: Event) -> None:
    """Pass *event* on. A watcher that fails must not cost the user a result."""
    if on_event is None:
        return
    try:
        on_event(event)
    except Exception:
        logging.getLogger(__name__).exception("a watcher of the run failed")
