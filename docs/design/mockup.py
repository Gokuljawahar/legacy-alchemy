"""Design mockup of the terminal session. Sample data only; not product code.

    uv run --no-project --with "textual>=8.2,<9" docs/design/mockup.py [screen] [--light]
    uv run --no-project --with "textual>=8.2,<9" docs/design/mockup.py --export docs/design/screens

Screens: start, answer, agents, review. Ctrl+Q quits.
"""

# ruff: noqa: E501
from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.theme import Theme
from textual.widgets import Input, Static

# Colour has one meaning each. Gold is "you": your input, your turn, your focus.
DARK = Theme(
    name="alchemy-dark",
    dark=True,
    primary="#e3b341",
    background="#0f1216",
    surface="#171b21",
    panel="#1f252d",
    foreground="#e6e9ee",
    variables={
        "you": "#e3b341",
        "run": "#82aaff",
        "ok": "#7fd19b",
        "bad": "#ff8f8f",
        "dim": "#98a2b3",
        "line": "#2b323c",
        "cite": "#2a2613",
    },
)
LIGHT = Theme(
    name="alchemy-light",
    dark=False,
    primary="#7a5200",
    background="#fcfbf8",
    surface="#f3f1eb",
    panel="#e9e6dd",
    foreground="#1d2127",
    variables={
        "you": "#7a5200",
        "run": "#1d55b0",
        "ok": "#1b6b36",
        "bad": "#a8231c",
        "dim": "#565f6d",
        "line": "#d8d4c8",
        "cite": "#f6e9c4",
    },
)

CSS = """
Screen { background: $background; color: $foreground; }
#top { height: 1; padding: 0 2; background: $surface; }
#top .left { width: 1fr; }
#top .right { width: auto; }
#talk { height: 1fr; padding: 1 2 0 2; scrollbar-size-vertical: 1;
        scrollbar-color: $line; scrollbar-background: $background; }
.said { margin: 0 0 1 0; }
.body { margin: 0 0 1 2; max-width: 92; height: auto; }
.card { margin: 0 0 1 2; max-width: 92; height: auto; padding: 0 2;
        background: $surface; border-left: thick $you; }
.agents { margin: 0 0 1 2; max-width: 92; height: auto; }
.row { height: 1; }
.row .state { width: 13; }
.row .name { width: 18; }
.row .what { width: 1fr; color: $dim; }
.row .time { width: 7; text-align: right; color: $dim; }
.rule { height: 1; margin: 0 0 0 2; max-width: 92; color: $line; }
#start { height: 1fr; align: left middle; padding: 0 6; }
#start Static { height: auto; }
#review { height: 1fr; }
#rules { width: 46; height: 1fr; padding: 1 2; background: $surface; }
#source { width: 1fr; padding: 1 2; }
.narrow #rules { display: none; }
#where { display: none; margin: 0 0 1 0; }
.narrow #where { display: block; }
.narrow .row .name { width: 10; }
.narrow #facts { display: none; }
#facts { width: auto; }
#brand { width: auto; }
#gap { width: 1fr; }
#ask { height: 3; margin: 0 2; border: round $line; background: $background;
       padding: 0 1; }
#ask:focus { border: round $you; background: $background; background-tint: $background 0%; }
#ask > .input--placeholder { color: $dim; }
#keys { height: 1; padding: 0 3; color: $dim; }
"""


def row(state: str, name: str, what: str, time: str) -> Horizontal:
    return Horizontal(
        Static(state, classes="state"),
        Static(name, classes="name"),
        Static(what, classes="what"),
        Static(time, classes="time"),
        classes="row",
    )


RUNNING = "[$run]● running[/]"
DONE = "[$ok]✓ accepted[/]"
YOU = "[$you]◆ needs you[/]"
WAIT = "[$dim]○ waiting[/]"


class Mockup(App[None]):
    CSS = CSS
    TITLE = "Legacy Alchemy"
    ENABLE_COMMAND_PALETTE = False
    AUTO_FOCUS = None

    def __init__(self, screen_name: str = "start", light: bool = False) -> None:
        super().__init__()
        self.which = screen_name
        self.light = light
        self.register_theme(DARK)
        self.register_theme(LIGHT)
        self.theme = "alchemy-light" if self.light else "alchemy-dark"

    def compose(self) -> ComposeResult:
        right = {
            "start": "[$dim]Kiro[/]",
            "answer": "[$dim]Kiro[/]",
            "agents": "[$run]● 2 agents[/]  [$dim]·  $1.84 of $5.00[/]",
            "review": "[$you]◆ 1 decision[/]  [$dim]·  $2.31 of $5.00[/]",
        }[self.which]
        with Horizontal(id="top"):
            yield Static("[b]Legacy Alchemy[/]  [$dim]billing-system[/]", id="brand")
            yield Static("[$dim]  ·  COBOL  ·  412 files[/]", id="facts")
            yield Static("", id="gap")
            yield Static(right, classes="right")
        yield from getattr(self, f"_{self.which}")()
        hint = {
            "start": "Ask about the code, or type / for commands",
            "answer": "Ask a follow-up",
            "agents": "You can keep asking while agents work",
            "review": "Reason for rejecting, or a question about this rule",
        }[self.which]
        yield Input(placeholder=hint, id="ask")
        yield Static(
            {
                "start": "/ commands    ? help    Ctrl+D quit",
                "answer": "/ commands    ? help    Ctrl+D quit",
                "agents": "Ctrl+C stop agents    Ctrl+O details    ? help",
                "review": "↑↓ rule    A approve LATEFEE    R reject    Tab write    Esc back",
            }[self.which],
            id="keys",
        )

    # -- screens ----------------------------------------------------------

    def _start(self) -> ComposeResult:
        with Vertical(id="start"):
            yield Static(
                "[b]Good to see you again.[/]\n"
                "[$dim]412 files indexed  ·  38 specs approved  ·  "
                "3 waiting for you[/]\n"
            )
            yield Static(
                "[$you]›[/] What does this system do?\n"
                "[$you]›[/] Which job runs INTCALC?\n"
                "[$you]›[/] /review  [$dim]look at the 3 waiting specs[/]\n"
            )
            yield Static(
                "[$dim]4 files could not be read completely.  /problems shows them.[/]"
            )

    def _answer(self) -> ComposeResult:
        with VerticalScroll(id="talk"):
            yield Static(
                "[$you]›[/] [b]What happens when a payment is late?[/]", classes="said"
            )
            yield Static(
                "[$dim]✓ searched “late”  ✓ callers of LATEFEE  ✓ read LATEFEE.cbl[/]",
                classes="body",
            )
            yield Static(
                "A late fee is added once per billing cycle, by the program "
                "[b]LATEFEE[/].\n\n"
                "  1.  A payment counts as late [b]10 days[/] after the due date."
                "  [$run]LATEFEE.cbl:120[/]\n"
                "  2.  The fee is 2% of the open amount, at least 5.00."
                "  [$run]LATEFEE.cbl:134–151[/]\n"
                "  3.  Accounts in group HOLD are skipped."
                "  [$run]LATEFEE.cbl:98[/]\n\n"
                "The nightly job [b]BILLNITE[/] runs it after posting payments."
                "  [$run]BILLNITE.jcl:44[/]",
                classes="body",
            )
            yield Static(
                "[$dim]~ Likely, not certain: CUSTMNT also calls it, through a "
                "variable.[/]  [$run]CUSTMNT.cbl:310[/]",
                classes="body",
            )
            yield Static(
                "[b]Write a reviewed spec for LATEFEE and the 2 files it needs?[/]\n"
                "[$dim]About 6 agent calls.  Nothing starts until you confirm.[/]\n"
                "[$you]Enter[/] start    [$you]Esc[/] not now",
                classes="card",
            )

    def _agents(self) -> ComposeResult:
        with VerticalScroll(id="talk"):
            yield Static("[$you]›[/] [b]/specs src/billing[/]", classes="said")
            yield Static(
                "[b]Writing specs[/]  [$dim]step 2 of 5  ·  15 modules[/]\n"
                "[$ok]━━━━━━━━━━━━━━━━━━━━━━━━[/][$run]━━━━[/]"
                "[$line]━━━━━━━━━━━━━━━━[/]  "
                "[$dim]9 of 15[/]",
                classes="body",
            )
            with Vertical(classes="agents"):
                yield row(RUNNING, "LATEFEE", "Reviewer checks 7 rules", "0:41")
                yield row(RUNNING, "INTCALC", "Analyst reads 2 copybooks", "1:12")
                yield row(YOU, "CUSTMNT", "rejected twice: rule 4 has no proof", "")
                yield row(DONE, "PAYPOST", "12 rules", "2:05")
                yield row(WAIT, "BILLRPT", "after INTCALC", "")
                yield Static("[$dim]and 8 accepted, 2 waiting[/]", classes="row")
            yield Static("[$you]›[/] [b]Who uses the rate table?[/]", classes="said")
            yield Static(
                "Three programs read [b]RATE_TABLE[/]; only RATEMNT writes it."
                "  [$run]RATEMNT.cbl:207[/]",
                classes="body",
            )

    def _review(self) -> ComposeResult:
        with Horizontal(id="review"):
            yield Static(
                "[b]LATEFEE[/]  [$dim]7 rules[/]\n"
                "[$ok]✓ reviewer accepted[/]\n\n"
                "  001  Grace period\n"
                "[$you]▌[/] [b]002  Fee amount[/]\n"
                "  003  Accounts on hold\n"
                "  004  One fee per cycle\n"
                "  005  Rounding  [$you]◆ low confidence[/]\n"
                "  006  Posting\n"
                "  007  Audit record\n\n"
                "[$dim]1 open question[/]\n"
                "Is the 5.00 minimum the same\nfor every currency?",
                id="rules",
            )
            with Vertical(id="source"):
                yield Static(
                    "[b]LATEFEE[/]  [$dim]rule 2 of 7[/]  [$ok]✓ reviewer accepted[/]",
                    id="where",
                )
                yield Static(
                    "[b]The late fee is 2% of the open amount, at least 5.00.[/]\n\n"
                    "[$run]LATEFEE.cbl[/]  [$dim]lines 134–139[/]\n\n"
                    "[$dim]  132[/]        [$dim]2200-CALC-FEE.[/]\n"
                    "[$dim]  133[/]       [$dim]* FEE FOR LATE ACCOUNTS[/]\n"
                    "[on $cite][$you]▌[/][$dim] 134[/]            COMPUTE WS-FEE ROUNDED =      [/]\n"
                    "[on $cite][$you]▌[/][$dim] 135[/]                WS-OPEN-AMT * WS-FEE-PCT  [/]\n"
                    "[on $cite][$you]▌[/][$dim] 136[/]            END-COMPUTE                   [/]\n"
                    "[on $cite][$you]▌[/][$dim] 137[/]            IF WS-FEE < WS-MIN-FEE        [/]\n"
                    "[on $cite][$you]▌[/][$dim] 138[/]                MOVE WS-MIN-FEE TO WS-FEE [/]\n"
                    "[on $cite][$you]▌[/][$dim] 139[/]            END-IF                        [/]\n"
                    "[$dim]  140[/]            [$dim]PERFORM 2300-POST-FEE.[/]\n",
                )

    def on_mount(self) -> None:
        self.set_class(self.size.width < 100, "narrow")
        # In a review the rule list has the keys, so that A and R are not typed.
        self.set_focus(None if self.which == "review" else self.query_one("#ask"))


async def export(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    shots = [
        ("start", False, (110, 26), "1-start"),
        ("answer", False, (110, 30), "2-answer"),
        ("agents", False, (110, 28), "3-agents"),
        ("review", False, (110, 28), "4-review"),
        ("answer", True, (110, 30), "5-light"),
        ("agents", False, (80, 24), "6-small-window"),
        ("review", False, (80, 24), "7-small-review"),
    ]
    for which, light, size, name in shots:
        app = Mockup(which, light)
        async with app.run_test(size=size) as pilot:
            await pilot.pause()
            app.save_screenshot(f"{name}.svg", path=str(folder))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("screen", nargs="?", default="start")
    p.add_argument("--light", action="store_true")
    p.add_argument("--export", type=Path)
    a = p.parse_args()
    if a.export:
        asyncio.run(export(a.export))
    else:
        Mockup(a.screen, a.light).run()
