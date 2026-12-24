# Design of the terminal session

This is the look the product must have. The pictures come from a real Textual program with sample data, [`mockup.py`](mockup.py), so everything here is known to work in a terminal.

```bash
uv run --no-project --with "textual>=8.2,<9" docs/design/mockup.py answer      # start, answer, agents, review
uv run --no-project --with "textual>=8.2,<9" docs/design/mockup.py answer --light
```

## Start
![Start](screens/1-start.svg)

## Ask
![Ask](screens/2-answer.svg)

## Agents at work
![Agents](screens/3-agents.svg)

## Review and approve
![Review](screens/4-review.svg)

## Light theme
![Light](screens/5-light.svg)

## 80 by 24
![Small window](screens/6-small-window.svg)
![Small review](screens/7-small-review.svg)

## Principles

1. **Calm.** One line at the top, one input at the bottom, the conversation between them. No boxes inside boxes, no banner, no logo made of letters, no emoji, no jokes.
2. **Gold means you.** Your input, your focus, your decision. If nothing but the input is gold, nothing waits for you.
3. **Show the proof.** Every statement about code ends with its source, always in the same colour.
4. **Say what is not certain.** Likely connections start with `~` and say why.
5. **Nothing happens by surprise.** What costs money or changes something is shown first and names what it will do.

## Colour

Each colour has one meaning. Use the names, never a hex value, outside the theme file.

| Name | Meaning | Dark | Light |
|---|---|---|---|
| `foreground` | text | `#e6e9ee` | `#1d2127` |
| `dim` | less important text | `#98a2b3` | `#565f6d` |
| `you` | needs or belongs to the user | `#e3b341` | `#7a5200` |
| `run` | running; source locations | `#82aaff` | `#1d55b0` |
| `ok` | finished and accepted | `#7fd19b` | `#1b6b36` |
| `bad` | failed | `#ff8f8f` | `#a8231c` |
| `line` | borders only, never text | `#2b323c` | `#d8d4c8` |

Every text colour has a contrast of at least 4.5 to 1 on every background it is used on (WCAG AA). Lowest measured: 5.3. A test must keep it so.

## States

Always sign, word and colour together, so the meaning survives without colour.

`● running` `✓ accepted` `◆ needs you` `○ waiting` `✗ failed` `~ likely`

## Layout

- Text is at most 92 columns wide. Everything the program says is indented by 2; what the user typed starts at the edge with `›`.
- One empty line between blocks. Never two.
- At 100 columns and more, a review shows rules and source side by side. Below that, it shows one rule at a time. 80 by 24 is the smallest size that must work well.
- Long names are shortened in the middle, so the end of a path stays visible. Source code is never wrapped; it scrolls sideways.
- Columns line up. Numbers and times are right-aligned.

## Words

- Short sentences, plain words, sentence case. "9 of 15", not "Progress: 60.0%".
- Name the thing: "A approve LATEFEE", not "OK".
- An error says what happened, what still works, and what to do next. Never show a stack trace; write it to the log and say where it is.

## Keyboard and accessibility

- Everything works with the keyboard. The bottom line shows the keys that work now.
- Single letters act only when the input does not have the focus.
- Follow the terminal: `NO_COLOR`, light or dark background, and reduced motion. Animation is at most a change of the running sign, and never the only sign.
- If a font lacks a sign, `/settings` offers plain ASCII signs.
- Screen readers struggle with full-screen programs. Every result is also available as plain text: `legacy-alchemy status`, `spec show`, and `--json`.
- Speed is part of quality: the first screen in under a second, and typing never waits for work in the background.
