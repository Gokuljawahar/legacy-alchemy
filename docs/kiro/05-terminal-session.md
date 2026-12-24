# 05. The terminal session

**Goal.** Typing `legacy-alchemy` opens an interactive session that feels like Claude Code. See the drawing in section 10 of the architecture.

**New dependency, approved:** `textual>=8.2,<9` (MIT). Check its current documentation before using an API; do not rely on memory.

## The design is given

`docs/design/README.md` shows every screen and explains colour, signs, layout, words and keys. `docs/design/mockup.py` is a running Textual program that draws them. Take its two themes and its styles as your starting point, then replace its sample data with real widgets. Do not copy its structure: it is a drawing, not an architecture.

This prompt builds the start screen, the conversation, the input and the key line, in both themes. Agents and review follow in 06.

## Steps

1. `tui/app.py`: a Textual app that owns a `Session`, sends lines to `submit` and shows each `SessionEvent`. Events come from other threads, so hand them to the app with Textual's thread-safe call.
2. Input: Enter sends. A documented key makes a new line. Up and Down go through earlier input, kept per project. `/` shows matching commands from the engine's table. Tab completes commands and paths.
3. `legacy-alchemy` without arguments:
   - in a terminal, inside a project: open the session
   - in a terminal, not a project yet: offer to create one here, asking for the source folder. Detect likely languages. Nothing is written before the user agrees.
   - no terminal: print help and exit with code 0
4. Ctrl+C stops running agents, or clears the input when none run. It never quits. Ctrl+D quits; if agents run, it asks first.
5. Update the README: the session comes first, scripted commands after it.

## Take care

- `tui/` holds no logic. A decision such as "may this start?" belongs in `session/`. Only `tui/` imports `textual`, and only when the session opens, so `legacy-alchemy --help` stays fast. Add a test for both.
- Text from source files and agents is untrusted. Show it so that Rich or Textual markup and terminal escape codes in it have no effect. Test it with `[bold red]` and an escape sequence in a file name.
- Windows Terminal, PowerShell and the VS Code terminal must work. So must an 80-column window and a light background.
- Colour is never the only sign of a state. Use a word or symbol too.
- Quality before quantity. Leave a feature out rather than ship it half finished. No tabs, no mouse-only features, no settings beyond theme and plain signs.
- One theme file holds all colours. A test measures the contrast of every text colour on every background it is used on (at least 4.5 to 1), and another finds hex colours outside that file.
- The answer to a slow action appears within 0.1 seconds, at least as "working". Typing never waits.

## Tests

Textual's `run_test` with a fake session: send a line, see the answer; complete a command; Ctrl+C with and without agents; 80 columns; untrusted markup; `NO_COLOR`; every action by keyboard. No pixel comparison in tests; pictures go into the pull request.

## Line budget

About 450 lines, with the styles in one `.tcss` file.

## Try it yourself

Open it in Windows Terminal in a new folder with COBOL files. Create the project, `/index`, `/status`, `/callers <program>`, resize the window, quit, open again.
