"""The terminal session, driven by keys (docs/kiro, prompt 05)."""

from __future__ import annotations

import asyncio
import re
import subprocess
import sys
import threading
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner
from textual.message_pump import MessagePump
from textual.pilot import Pilot
from textual.widgets import Static

import legacy_alchemy
from legacy_alchemy.cli import main
from legacy_alchemy.session.commands import COMMANDS
from legacy_alchemy.session.events import ConfirmNeeded, Problem, Table, Text
from legacy_alchemy.tui.app import SessionApp
from legacy_alchemy.tui.prompt import Prompt
from legacy_alchemy.tui.theme import BEHIND, DARK, LIGHT, TEXT
from legacy_alchemy.workflow.runners import FakeRunner, RunRequest
from legacy_alchemy.workflow.stages.specs import Options
from tests.linelang import register_line_language
from tests.workflow.helpers import agents, make_project

SMALL = {"base.tl": "def b\n", "x/a.tl": "def a\ncall b\n"}
Script = Callable[[SessionApp, "Pilot[None]"], Awaitable[None]]


@pytest.fixture(autouse=True)
def _own_home(tmp_path_factory: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LEGACY_ALCHEMY_HOME", str(tmp_path_factory.mktemp("home")))
    monkeypatch.delenv("COLORFGBG", raising=False)
    monkeypatch.delenv("NO_COLOR", raising=False)


def drive(
    project: Path,
    script: Script,
    *,
    size: tuple[int, int] = (110, 40),
    respond: Any = None,
) -> SessionApp:
    """Run *script* against the session of *project*, with fake agents."""
    app = SessionApp(
        project,
        lambda: Options(project / ".legacy-alchemy", FakeRunner(respond or agents())),
    )

    async def run() -> None:
        async with app.run_test(size=size) as pilot:
            await settle(app, pilot)
            await script(app, pilot)

    asyncio.run(run())
    app.session.close()
    return app


async def settle(app: SessionApp, pilot: Pilot[None]) -> None:
    """Until nothing works in the background any more."""
    for _ in range(600):
        await pilot.pause(0.02)
        if not (app.pending or app.session.busy or app.busy_since):
            await app.workers.wait_for_complete()
            await pilot.pause()
            return
    raise AssertionError("the session did not come to rest")


async def until(pilot: Pilot[None], true: Callable[[], object]) -> None:
    for _ in range(600):
        if true():
            return
        await pilot.pause(0.02)
    raise AssertionError("it did not happen")


async def type_(app: SessionApp, pilot: Pilot[None], text: str) -> None:
    app.query_one(Prompt).insert(text)
    await pilot.press("enter")
    await settle(app, pilot)


def screen(app: SessionApp) -> str:
    """What is on the screen, line by line."""
    strips = app.screen._compositor.render_strips()
    return "\n".join("".join(s.text for s in strip).rstrip() for strip in strips)


@pytest.fixture
def project(tmp_path: Path) -> Path:
    make_project(tmp_path, SMALL)
    return tmp_path


def test_a_line_and_its_answer(project: Path) -> None:
    async def script(app: SessionApp, pilot: Pilot[None]) -> None:
        assert "2 files indexed" in screen(app)
        await type_(app, pilot, "/callers b")
        shown = screen(app)
        assert "› /callers b" in shown and "x/a.tl:2" in shown
        assert app.query_one(Prompt).text == ""

    drive(project, script)


def test_the_first_command_that_costs_money_waits_for_enter(project: Path) -> None:
    async def script(app: SessionApp, pilot: Pilot[None]) -> None:
        await type_(app, pilot, "/specs")
        assert "2 modules, at most 16 calls" in " ".join(screen(app).split())
        await pilot.press("escape")
        await settle(app, pilot)
        assert app.session.report is None and not app.query(".card")
        await type_(app, pilot, "/specs")
        await pilot.press("enter")
        await settle(app, pilot)
        assert app.session.report is not None
        await type_(app, pilot, "/approve")
        await pilot.press("enter")  # Enter alone never approves
        await settle(app, pilot)
        assert app.session.question is not None
        await type_(app, pilot, "yes")
        assert app.session.report.approval

    drive(project, script)


def test_completion(project: Path) -> None:
    async def script(app: SessionApp, pilot: Pilot[None]) -> None:
        prompt = app.query_one(Prompt)
        await pilot.press("/", "c")
        await pilot.pause()
        choices = str(app.query_one("#choices", Static).render())
        assert "/callers" in choices and COMMANDS["callees"].help in choices
        await pilot.press("a", "tab")
        assert prompt.text == "/calle"
        prompt.fill("/specs sr")
        await pilot.press("tab")
        assert prompt.text == "/specs src/"
        await pilot.press("x", "tab")
        assert prompt.text == "/specs src/x/"

    drive(project, script)


def test_history_is_kept_per_project(project: Path) -> None:
    async def first(app: SessionApp, pilot: Pilot[None]) -> None:
        await type_(app, pilot, "/status")
        await type_(app, pilot, "/callers b")

    async def second(app: SessionApp, pilot: Pilot[None]) -> None:
        prompt = app.query_one(Prompt)
        prompt.fill("draft")
        await pilot.press("up")
        assert prompt.text == "/callers b"
        await pilot.press("up", "up")
        assert prompt.text == "/status"
        await pilot.press("down", "down")
        assert prompt.text == "draft"

    drive(project, first)
    drive(project, second)


def test_ctrl_j_makes_a_new_line(project: Path) -> None:
    async def script(app: SessionApp, pilot: Pilot[None]) -> None:
        await pilot.press("a", "ctrl+j", "b")
        assert app.query_one(Prompt).text == "a\nb"

    drive(project, script)


def test_ctrl_c_clears_the_input_and_never_quits(project: Path) -> None:
    async def script(app: SessionApp, pilot: Pilot[None]) -> None:
        await pilot.press("a", "b", "ctrl+c")
        assert app.query_one(Prompt).text == ""
        await pilot.press("ctrl+c", "ctrl+c")
        assert app.is_running

    drive(project, script)


def _slow_agents() -> tuple[Any, threading.Event, threading.Event]:
    started, go = threading.Event(), threading.Event()

    def analyst(_module: str, _request: RunRequest) -> None:
        started.set()
        go.wait(20)

    return agents(analyst=analyst), started, go


def test_ctrl_c_stops_running_agents(project: Path) -> None:
    respond, started, go = _slow_agents()

    async def script(app: SessionApp, pilot: Pilot[None]) -> None:
        await type_(app, pilot, "/specs")
        await pilot.press("enter")
        await until(pilot, started.is_set)
        await pilot.press("d", "r", "a", "f", "t")  # typing goes on
        assert app.query_one(Prompt).text == "draft"
        await pilot.press("ctrl+c")
        await until(pilot, app.session.stop.is_set)
        go.set()
        await settle(app, pilot)
        assert app.is_running and app.query_one(Prompt).text == "draft"
        assert app.session.report is not None and app.session.report.stopped

    drive(project, script, respond=respond)


def test_quitting_asks_while_agents_work(project: Path) -> None:
    respond, started, go = _slow_agents()

    async def script(app: SessionApp, pilot: Pilot[None]) -> None:
        await type_(app, pilot, "/specs")
        await pilot.press("enter")
        await until(pilot, started.is_set)
        await pilot.press("ctrl+d")
        await pilot.pause()
        assert app.is_running and "Agents are working" in screen(app)
        go.set()
        await pilot.press("ctrl+d")
        await until(pilot, lambda: not app.is_running)

    app = drive(project, script, respond=respond)
    assert not app.session.agents


def test_the_clock_ends_with_the_line_it_updates(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It ticks each second. Closing in that moment must not end in an error."""
    original = MessagePump.set_interval

    def fast(self: MessagePump, _: float, *args: Any, **options: Any) -> Any:
        return original(self, 0.001, *args, **options)

    monkeypatch.setattr(MessagePump, "set_interval", fast)

    async def script(app: SessionApp, pilot: Pilot[None]) -> None:
        await pilot.pause()

    for _ in range(5):
        drive(project, script)


def test_untrusted_text_has_no_effect(project: Path) -> None:
    evil = "[bold red]x[/] \x1b[2J\x1b]0;t\x07 \u202egnp.exe [link=http://a]y[/link]"

    async def script(app: SessionApp, pilot: Pilot[None]) -> None:
        for event in (
            Text(evil),
            Problem(evil),
            Table(evil, ("Where", "Why"), ((evil, evil),)),
            ConfirmNeeded(evil, 1, 8),
        ):
            app.session.emit(event)
        await pilot.pause(0.1)
        shown = screen(app)
        assert shown.count("[bold red]x") >= 4
        assert not re.search("[\x00-\x09\x0b-\x1f\x7f-\x9f\u202e]", shown)

    drive(project, script)


def test_a_file_name_is_not_a_web_address(project: Path) -> None:
    async def script(app: SessionApp, pilot: Pilot[None]) -> None:
        app.session.emit(Text("see build.sh and http://a.example"))
        await pilot.pause(0.1)
        strips = app.screen._compositor.render_strips()
        styles = [s.style for strip in strips for s in strip if s.style]
        assert "build.sh" in screen(app)
        assert not any(style.underline for style in styles)

    drive(project, script)


def test_eighty_columns(project: Path) -> None:
    long = "src/a/very/long/path/that/does/not/fit/anywhere/PAYROLL-YEAR-END.cbl"

    async def script(app: SessionApp, pilot: Pilot[None]) -> None:
        row = (long, "COBOL", "accepted", "7", "why " * 30)
        app.session.emit(Table("t", ("Module", "Lang", "Spec", "Rules", "Why"), (row,)))
        await type_(app, pilot, "/help")
        app.query_one("#scroll").scroll_home(animate=False)
        await pilot.pause(0.1)
        shown = screen(app)
        assert "YEAR-END.cbl" in shown and "✓ accepted" in shown
        assert "›" in shown or "/help" in shown
        assert app.query_one("#keys").region.bottom == 24
        assert not app.query_one("#facts").display

    drive(project, script, size=(80, 24))


def test_settings_are_kept(project: Path) -> None:
    async def first(app: SessionApp, pilot: Pilot[None]) -> None:
        await type_(app, pilot, "/settings theme light")
        await type_(app, pilot, "/settings signs plain")
        assert app.theme == "light"

    async def second(app: SessionApp, pilot: Pilot[None]) -> None:
        await type_(app, pilot, "/status")
        shown = screen(app)
        assert app.theme == "light" and "o missing" in shown
        assert not re.search("[●✓◆○✗›]", shown)

    drive(project, first)
    drive(project, second)


def test_no_color(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NO_COLOR", "1")

    async def script(app: SessionApp, pilot: Pilot[None]) -> None:
        await type_(app, pilot, "/status")
        assert app.no_color and "○ missing" in screen(app)

    drive(project, script)


def test_a_new_project_is_only_created_after_a_yes(tmp_path: Path) -> None:
    register_line_language()
    (tmp_path / "code").mkdir()
    (tmp_path / "code" / "a.tl").write_text("def a\n", encoding="utf-8")

    async def script(app: SessionApp, pilot: Pilot[None]) -> None:
        assert "not a project yet" in screen(app)
        await type_(app, pilot, "nowhere")
        assert "no folder nowhere" in screen(app)
        await type_(app, pilot, "code")
        assert "Create a project here and read code?" in screen(app)
        await pilot.press("escape")
        await pilot.pause()
        assert [p.name for p in tmp_path.iterdir()] == ["code"]
        await type_(app, pilot, "code")
        await pilot.press("enter")
        await settle(app, pilot)
        assert (tmp_path / ".legacy-alchemy" / "state.db").exists()
        assert "1 file:" in screen(app)

    drive(tmp_path, script)


def test_without_a_terminal_it_prints_help(tmp_path: Path) -> None:
    result = CliRunner().invoke(main, [])
    assert result.exit_code == 0 and "Usage:" in result.output


def test_textual_is_loaded_only_by_the_session() -> None:
    code = "import sys, legacy_alchemy.cli; print('textual' in sys.modules)"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert done.stdout.strip() == "False", done.stderr
    src = Path(legacy_alchemy.__file__).parent
    users = {
        p.relative_to(src).parts[0]
        for p in src.rglob("*.py")
        if re.search(r"^\s*(from|import) textual", p.read_text("utf-8"), re.M)
    }
    assert users == {"tui"}


def _luminance(colour: str) -> float:
    parts = [int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (
        p / 12.92 if p <= 0.03928 else ((p + 0.055) / 1.055) ** 2.4 for p in parts
    )
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


@pytest.mark.parametrize("colours", [DARK, LIGHT], ids=["dark", "light"])
def test_every_text_colour_can_be_read(colours: dict[str, str]) -> None:
    for text in TEXT:
        for behind in BEHIND:
            a, b = _luminance(colours[text]), _luminance(colours[behind])
            assert (max(a, b) + 0.05) / (min(a, b) + 0.05) >= 4.5, (text, behind)


def test_colours_live_in_one_file() -> None:
    folder = Path(legacy_alchemy.__file__).parent / "tui"
    for path in folder.iterdir():
        if path.suffix in (".py", ".tcss") and path.name != "theme.py":
            assert not re.search(r"#[0-9a-fA-F]{6}\b", path.read_text("utf-8")), path
