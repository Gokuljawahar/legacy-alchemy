"""The input: history, completion and more than one line."""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Iterable
from pathlib import Path

from textual import events
from textual.message import Message
from textual.widgets import TextArea

HISTORY_FILE = "history.jsonl"
KEPT = 500


class History:
    """Earlier input of one project. Up and Down walk through it."""

    def __init__(self, legacy_dir: Path) -> None:
        self.file = legacy_dir / HISTORY_FILE
        self.lines: list[str] = []
        try:
            saved = self.file.read_text(encoding="utf-8").splitlines()
            self.lines = [str(json.loads(line)) for line in saved][-KEPT:]
        except (OSError, ValueError):
            pass  # a lost history is no reason to stop
        self.at = len(self.lines)
        self.draft = ""

    def add(self, text: str) -> None:
        if text and (not self.lines or self.lines[-1] != text):
            self.lines.append(text)
            if self.file.parent.is_dir():
                kept = "".join(json.dumps(t) + "\n" for t in self.lines[-KEPT:])
                try:
                    self.file.write_text(kept, encoding="utf-8", newline="\n")
                except OSError:
                    pass
        self.at = len(self.lines)

    def move(self, step: int, current: str) -> str:
        if self.at == len(self.lines):
            self.draft = current
        self.at = min(max(self.at + step, 0), len(self.lines))
        return self.draft if self.at == len(self.lines) else self.lines[self.at]


def candidates(text: str, commands: Iterable[str], project: Path) -> list[str]:
    """What *text* can become: a command, or a command with a path."""
    if not text.startswith("/") or "\n" in text:
        return []
    name, space, argument = text.partition(" ")
    if not space:
        return [f"/{c} " for c in commands if c.startswith(name[1:])]
    folder, start = os.path.split(argument)
    try:
        found = sorted(os.scandir(project / folder), key=lambda e: e.name)
        return [
            f"{name} {Path(folder, e.name).as_posix()}{'/' if e.is_dir() else ''}"
            for e in found
            if e.name.lower().startswith(start.lower())
            and (start.startswith(".") or not e.name.startswith("."))
        ]
    except OSError:
        return []


class Prompt(TextArea):
    class Sent(Message):
        def __init__(self, text: str) -> None:
            super().__init__()
            self.text = text

    class Dismissed(Message):
        """Escape on an empty input."""

    def __init__(
        self, earlier: History, complete: Callable[[str], list[str]], hint: str
    ) -> None:
        super().__init__(id="ask", placeholder=hint, highlight_cursor_line=False)
        self.earlier = earlier
        self.complete = complete

    def fill(self, text: str) -> None:
        self.text = text
        self.move_cursor(self.document.end)

    async def _on_key(self, event: events.Key) -> None:
        if not self._handled(event.key):
            await super()._on_key(event)
            return
        event.stop()
        event.prevent_default()

    def _handled(self, key: str) -> bool:
        if key == "enter":
            text = self.text.strip()
            self.earlier.add(text)
            self.fill("")
            self.post_message(self.Sent(text))
        elif key == "ctrl+j":
            self.insert("\n")
        elif key == "up" and self.cursor_at_first_line:
            self.fill(self.earlier.move(-1, self.text))
        elif key == "down" and self.cursor_at_last_line:
            self.fill(self.earlier.move(1, self.text))
        elif key == "tab":
            found = self.complete(self.text)
            common = os.path.commonprefix(found)
            if len(common) > len(self.text) or len(found) == 1:
                self.fill(common)
        elif key == "escape":
            if self.text:
                self.fill("")
            else:
                self.post_message(self.Dismissed())
        else:
            return False
        return True
