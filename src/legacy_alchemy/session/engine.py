"""The session engine. Every interface that starts work goes through it.

`submit` takes one line and returns at once. What happens is passed to `emit`,
which is called from several threads. Quick commands run in the caller's
thread, long ones in a single background thread, so reading goes on while
agents work and there is never more than one run.
"""

from __future__ import annotations

import difflib
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from legacy_alchemy.services.query import NoIndex
from legacy_alchemy.session.commands import COMMANDS, UserError
from legacy_alchemy.session.events import (
    Busy,
    ConfirmNeeded,
    Idle,
    Problem,
    Table,
    Text,
)
from legacy_alchemy.workflow.events import Event
from legacy_alchemy.workflow.lock import RunLocked
from legacy_alchemy.workflow.run import RunReport
from legacy_alchemy.workflow.stages.specs import Options

SessionEvent = Event | Text | Table | Problem | ConfirmNeeded | Busy | Idle


@dataclass(frozen=True)
class Question:
    """A command returns this instead of doing something the user must allow."""

    ask: ConfirmNeeded
    action: Action


#: Work that may end in a question.
Action = Callable[[], Question | None]


class Session:
    def __init__(
        self,
        project: Path,
        new_options: Callable[[], Options],
        emit: Callable[[SessionEvent], None],
        author: str,
    ) -> None:
        """*new_options* is called for each run, because a runner that was
        stopped stays stopped. *author* signs approvals."""
        self.project = project
        self.legacy_dir = project / ".legacy-alchemy"
        self.new_options = new_options
        self.emit = emit
        self.author = author
        #: the user agreed once in this session that agents cost money
        self.cost_agreed = False
        #: how the last run or approval ended
        self.report: RunReport | None = None
        self.stop = threading.Event()
        self._lock = threading.Lock()
        self._busy = ""
        self._question: Question | None = None
        self._idle = threading.Event()
        self._idle.set()

    @property
    def question(self) -> ConfirmNeeded | None:
        return self._question.ask if self._question else None

    def submit(self, line: str) -> None:
        line = line.strip()
        if not line:
            return
        question, self._question = self._question, None
        if question is not None and line.lower() in ("y", "yes"):
            self._start(question.ask.question, question.action)
        elif question is not None and line.lower() in ("n", "no"):
            self.emit(Text("Nothing was changed."))
        elif line.startswith("/"):
            self._command(line)
        else:
            self.emit(
                Text("Questions come with the next version. `/help` lists what works.")
            )

    def wait(self, timeout: float | None = None) -> bool:
        """Until the background work is done. False: the time ran out."""
        if timeout is not None:
            return self._idle.wait(timeout)
        while not self._idle.wait(0.2):  # Ctrl+C gets through between two waits
            pass
        return True

    def close(self) -> None:
        """Stop the agents and wait until they are gone."""
        self._question = None
        self.stop.set()
        self.wait()

    def _command(self, line: str) -> None:
        name, _, argument = line[1:].partition(" ")
        command = COMMANDS.get(name)
        if command is None:
            near = difflib.get_close_matches(name, COMMANDS, n=1)
            hint = f"Did you mean `/{near[0]}`?" if near else "`/help` lists them."
            self.emit(Problem(f"There is no command `/{name}`. {hint}"))
            return

        def action() -> Question | None:
            return command.run(self, argument.strip())

        if command.background:
            self._start(line, action)
        else:
            self._ask(self._guarded(action))

    def _start(self, what: str, action: Action) -> None:
        with self._lock:
            busy = self._busy
            if not busy:
                self._busy = what
                self.stop.clear()
                self._idle.clear()
        if busy:
            self.emit(Problem(f"`{busy}` is still working. `/stop` stops it."))
            return
        self.emit(Busy(what))
        threading.Thread(target=self._work, args=(action,), daemon=True).start()

    def _work(self, action: Action) -> None:
        question = self._guarded(action)
        # not busy any more before the question, so that it can be answered
        with self._lock:
            self._busy = ""
        self.emit(Idle())
        self._ask(question)
        with self._lock:
            if not self._busy:  # the answer may have started new work already
                self._idle.set()

    def _ask(self, question: Question | None) -> None:
        if question is not None:
            self._question = question
            self.emit(question.ask)

    def _guarded(self, action: Action) -> Question | None:
        try:
            return action()
        except NoIndex:
            self.emit(Problem("Nothing is indexed yet. `/index <folder>` does it."))
        except (UserError, RunLocked) as exc:
            self.emit(Problem(str(exc)))
        except Exception as exc:  # the session outlives a failing command
            logging.getLogger(__name__).exception("a command failed")
            self.emit(Problem(f"Something went wrong: {exc}. The session goes on."))
        return None
