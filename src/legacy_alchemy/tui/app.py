"""The screen of the interactive session. It sends lines to `Session.submit`
and shows the events that come back."""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, ClassVar

from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.content import Content
from textual.message import Message
from textual.widget import Widget
from textual.widgets import Static

from legacy_alchemy.grammars import home
from legacy_alchemy.init import create_project, is_initialized
from legacy_alchemy.session.commands import Command, UserError
from legacy_alchemy.session.engine import Session, SessionEvent
from legacy_alchemy.session.events import (
    Busy,
    ConfirmNeeded,
    Idle,
    Problem,
    Table,
    Text,
    count,
    describe,
)
from legacy_alchemy.session.project import Overview, author, languages_in, overview
from legacy_alchemy.tui.blocks import TableBlock, answer, clean
from legacy_alchemy.tui.prompt import History, Prompt, candidates
from legacy_alchemy.tui.theme import PLAIN, THEMES, terminal_theme
from legacy_alchemy.workflow.stages.specs import Options

NARROW = 100
KEYS = "/ commands    Ctrl+J new line    Ctrl+D quit"
SETTINGS = {"theme": ("dark", "light"), "signs": ("full", "plain")}


def _settings_file() -> Path:
    return home() / "session.json"


def load_settings() -> dict[str, str]:
    settings = {"theme": terminal_theme(), "signs": "full"}
    try:
        saved = json.loads(_settings_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return settings
    if isinstance(saved, dict):
        settings |= {k: v for k, v in saved.items() if v in SETTINGS.get(k, ())}
    return settings


def _count(files: dict[str, int]) -> str:
    """COBOL 412, JCL 8  ·  420 files"""
    names = ", ".join(f"{k} {n}" if len(files) > 1 else k for k, n in files.items())
    return f"{names}  ·  {count(sum(files.values()), 'file')}"


class SessionApp(App[None]):
    CSS_PATH = "session.tcss"
    TITLE = "Legacy Alchemy"
    ENABLE_COMMAND_PALETTE = False
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("ctrl+c", "interrupt", priority=True, show=False),
        Binding("ctrl+d,ctrl+q", "quit", priority=True, show=False),
        Binding("pageup", "page(-1)", priority=True, show=False),
        Binding("pagedown", "page(1)", priority=True, show=False),
    ]

    class Said(Message):
        """An event of the session, handed over from its thread; None when a
        line was dealt with."""

        def __init__(self, event: SessionEvent | None) -> None:
            super().__init__()
            self.event = event

    def __init__(self, project: Path, new_options: Callable[[], Options]) -> None:
        super().__init__()
        self.settings = load_settings()
        for theme in THEMES.values():
            self.register_theme(theme)
        self.theme = self.settings["theme"]
        self.project = project
        own = {
            "settings": Command(self._set, "colours and signs", "[<name> <value>]"),
            "quit": Command(self._quit, "stop the agents and leave"),
        }
        self.session = Session(
            project,
            new_options,
            self._hear,
            author(project),
            own,
        )
        #: one line after the other, away from the screen: reading a large
        #: index takes a moment, and typing must not wait for it
        self.lines = ThreadPoolExecutor(1, "session-line")
        self.pending = 0
        self.busy_since = 0.0
        self.leaving = False
        self.card: Widget | None = None
        #: the source folder of a project that does not exist yet
        self.new_source: str | None = None

    def _hear(self, event: SessionEvent) -> None:
        self.post_message(self.Said(event))  # may be called from any thread

    # -- parts ---------------------------------------------------------------

    def compose(self) -> ComposeResult:
        with Horizontal(id="top"):
            yield Static(
                self._line("[b]Legacy Alchemy[/]  [$dim]$n[/]", n=self.project.name)
            )
            yield Static("", id="facts")
            yield Static("", id="gap")
            yield Static("", id="state")
        with VerticalScroll(id="scroll", can_focus=False):
            yield Vertical(id="talk")
        yield Static("", id="busy")
        yield Static("", id="choices")
        yield Prompt(History(self.session.legacy_dir), self._complete, self._hint())
        yield Static(KEYS if self._is_project() else "Ctrl+D quit", id="keys")

    def on_mount(self) -> None:
        self.set_class(self.settings["signs"] == "plain", "plain")
        # its own clock, so that it stops when the line goes
        self.query_one("#busy").set_interval(1, self._show_busy)
        self.query_one("#scroll", VerticalScroll).anchor()
        self.query_one(Prompt).focus()
        if self._is_project():
            self._look()
        else:
            self._welcome(
                "[b]This folder is not a project yet.[/]\n"
                "Which folder holds the source code?  [$dim]Enter alone means this one."
                "[/]"
            )

    def on_resize(self) -> None:
        self.set_class(self.size.width < NARROW, "narrow")

    def _is_project(self) -> bool:
        return is_initialized(self.project)

    def _hint(self) -> str:
        if self._is_project():
            return "Type / for commands"
        return "Folder with the source code, for example src"

    def _signs(self, text: str) -> str:
        return text.translate(PLAIN) if self.settings["signs"] == "plain" else text

    def _line(self, markup: str, **values: Any) -> Content:
        """Our own markup; *values* are only ever text."""
        safe = {k: clean(self._signs(str(v))) for k, v in values.items()}
        return Content.from_markup(self._signs(markup), **safe)

    def _show(self, block: Widget, classes: str = "") -> Widget:
        block.set_classes(classes)
        self.query_one("#talk").mount(block)
        return block

    def _say(self, markup: str, classes: str = "", **values: Any) -> Widget:
        return self._show(Static(self._line(markup, **values)), classes)

    # -- the first look ------------------------------------------------------

    def _welcome(self, markup: str, **values: Any) -> None:
        for old in self.query("#start"):
            old.remove()
        self._say(markup, **values).id = "start"

    @work(thread=True)
    def _look(self) -> None:
        found = overview(self.session.legacy_dir)
        self.call_from_thread(self._show_overview, found)

    def _show_overview(self, found: Overview | None) -> None:
        if found is None:
            self._welcome(
                "Nothing is indexed yet.  [$you]/index <folder>[/] reads the source."
            )
            return
        self.query_one("#facts", Static).update(
            self._line("[$dim]  ·  $what[/]", what=_count(found.languages))
        )
        if self.query(".said"):
            return  # the conversation has begun
        done, waiting = found.modules["accepted"], found.modules["waiting for approval"]
        facts = (
            f"{count(found.files, 'file')} indexed  ·  {count(done, 'spec')} approved"
        )
        facts += f"  ·  {waiting} waiting for you" if waiting else ""
        next_steps = (
            "  [$you]/approve[/]  look at the waiting specs\n" if waiting else ""
        )
        markup = f"[b]Good to see you.[/]\n[$dim]$facts[/]\n\n{next_steps}"
        markup += "  [$you]/status[/]   where every module stands\n"
        markup += "  [$you]/specs[/]    write and review specs\n"
        markup += "  [$you]/help[/]     everything else"
        if found.problems:
            markup += "\n\n[$dim]$problems could not be read completely.[/]"
            markup += "  [$you]/problems[/] [$dim]shows them.[/]"
        broken = "; ".join(f"{name}: {why}" for name, why in found.broken.items())
        if broken:
            markup += "\n\n[$bad]✗[/] Language plug-ins that do not load: $broken"
        self._welcome(
            markup, facts=facts, problems=count(found.problems, "file"), broken=broken
        )

    # -- input ---------------------------------------------------------------

    def _complete(self, text: str) -> list[str]:
        return candidates(text, self.session.commands, self.project)

    @on(Prompt.Changed)
    def _suggest(self, event: Prompt.Changed) -> None:
        text = event.text_area.text
        found = self._complete(text) if self._is_project() else []
        lines = []
        for line in found[:8]:
            name = line[1:].strip()
            command = self.session.commands.get(name)
            what = f"  [$dim]{command.help}[/]" if command and " " not in text else ""
            lines.append(self._line(f"$line{what}", line=line.ljust(12)))
        if len(found) > 8:
            lines.append(self._line("[$dim]and $n more[/]", n=len(found) - 8))
        choices = self.query_one("#choices", Static)
        choices.update(Content("\n").join(lines))
        choices.set_class(bool(lines), "on")

    @on(Prompt.Sent)
    def _send(self, sent: Prompt.Sent) -> None:
        text = sent.text
        question = self.session.question
        if not self._is_project():
            self._set_up(text)
        elif text:
            self.submit(text)
        elif question and question.modules:  # Enter starts what was described
            self.submit("yes")

    @on(Prompt.Dismissed)
    def _dismiss(self) -> None:
        if not self._is_project():
            self._close_card()
            self.new_source = None
        elif self.session.question:
            self.submit("no")

    def submit(self, text: str) -> None:
        for start in self.query("#start"):
            start.remove()
        self._close_card()
        self._say("[$you]›[/] [b]$text[/]", "said", text=text)
        self.pending += 1
        self._show_busy()

        def work() -> None:
            self.session.submit(text)
            self.post_message(self.Said(None))

        self.lines.submit(work)

    # -- output --------------------------------------------------------------

    @on(Said)
    def _said(self, said: Said) -> None:
        event = said.event
        if event is None:
            self.pending -= 1
        elif isinstance(event, Text):
            self._show(answer(event.markdown))
        elif isinstance(event, Table):
            self._show(TableBlock(event, self.settings["signs"] == "plain"))
        elif isinstance(event, Problem):
            self._say("[$bad]✗[/] $why", why=event.message.replace("`", ""))
        elif isinstance(event, ConfirmNeeded):
            keys = "[$you]Enter[/] start    [$you]Esc[/] not now"
            if not event.modules:  # Enter alone must never approve
                keys = "Type [$you]yes[/] to do it    [$you]Esc[/] not now"
            self._ask(event.question, keys)
        elif isinstance(event, Busy):
            self.busy_since = time.monotonic()
        elif isinstance(event, Idle):
            self.busy_since = 0.0
            self._look()
        elif line := describe(event):
            self._say("$line", "events", line=line)
        self._show_busy()

    def _ask(self, question: str, keys: str) -> None:
        self._close_card()
        self.card = self._say(f"[b]$question[/]\n{keys}", "card", question=question)

    def _close_card(self) -> None:
        if self.card is not None:
            self.card.remove()
            self.card = None

    def _show_busy(self) -> None:
        what = ""
        if self.busy_since:
            seconds = int(time.monotonic() - self.busy_since)
            what = f"● working  {seconds // 60}:{seconds % 60:02}"
        elif self.pending:
            what = "● working"
        line = f"{what}    Ctrl+C stops the agents" if self.session.agents else what
        busy = self.query_one("#busy", Static)
        busy.update(self._line("[$run]$line[/]", line=line))
        busy.set_class(bool(what), "on")

    # -- keys ----------------------------------------------------------------

    def action_page(self, direction: int) -> None:
        talk = self.query_one("#scroll", VerticalScroll)
        if direction < 0:
            talk.scroll_page_up(animate=False)
        else:
            talk.scroll_page_down(animate=False)

    def action_interrupt(self) -> None:
        prompt = self.query_one(Prompt)
        selected = prompt.selected_text or self.screen.get_selected_text()
        if selected:
            self.copy_to_clipboard(selected)
            self.screen.clear_selection()
        elif self.session.agents:
            self.session.submit("/stop")
        else:
            prompt.fill("")

    async def action_quit(self) -> None:
        if self.session.agents and not self.leaving:
            self.leaving = True
            self._say(
                "[$you]◆[/] Agents are working. [$you]Ctrl+D[/] again stops them and "
                "leaves; [$you]/continue[/] goes on another day."
            )
            return
        self._say("[$dim]Leaving …[/]")
        self._leave()

    @work(thread=True, exclusive=True)
    def _leave(self) -> None:
        self.session.close()
        self.lines.shutdown(wait=False, cancel_futures=True)
        self.call_from_thread(self.exit)

    def _quit(self, _session: Session, _argument: str) -> None:
        self.call_from_thread(lambda: self.run_worker(self.action_quit()))

    def _set(self, session: Session, argument: str) -> None:
        name, _, value = argument.partition(" ")
        if value not in SETTINGS.get(name, ()):
            now = "\n".join(
                f"- `/settings {key} {' | '.join(values)}` (now {self.settings[key]})"
                for key, values in SETTINGS.items()
            )
            if argument:
                raise UserError(f"There is no such setting.\n{now}")
            session.emit(Text(now))
            return
        self.settings[name] = value
        file = _settings_file()
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(self.settings), encoding="utf-8", newline="\n")
        self.call_from_thread(self._apply_settings)
        session.emit(Text("Saved."))

    def _apply_settings(self) -> None:
        self.theme = self.settings["theme"]
        self.set_class(self.settings["signs"] == "plain", "plain")

    # -- a new project -------------------------------------------------------

    def _set_up(self, text: str) -> None:
        if self.new_source is not None and not text:
            create_project(self.project, self.project.name)
            source, self.new_source = self.new_source, None
            prompt = self.query_one(Prompt)
            prompt.earlier = History(self.session.legacy_dir)
            prompt.placeholder = self._hint()
            self.query_one("#keys", Static).update(KEYS)
            self.submit(f"/index {source}")
            return
        self._close_card()
        self.new_source = None
        self._detect(text or ".")

    @work(thread=True, exclusive=True)
    def _detect(self, folder: str) -> None:
        path = self.project / folder
        found = languages_in(path) if path.is_dir() else None
        self.call_from_thread(self._offer, folder, found)

    def _offer(self, folder: str, found: dict[str, int] | None) -> None:
        if not found:
            why = "There is no folder" if found is None else "No legacy source files in"
            self._say("[$bad]✗[/] $why $folder. Another one?", why=why, folder=folder)
            return
        self.new_source = folder
        self._ask(
            f"Create a project here and read {folder}? {_count(found)}. "
            "This adds .legacy-alchemy/ and .legacyignore to this folder.",
            "[$you]Enter[/] create    [$you]Esc[/] not now",
        )


def open_session(project: Path, new_options: Callable[[], Any]) -> None:
    app = SessionApp(project, new_options)
    log = home() / "session.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=log, encoding="utf-8", level=logging.WARNING)
    app.session.log_file = log
    app.run()
