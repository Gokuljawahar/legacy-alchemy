# 05. The terminal session

**Goal.** Typing `legacy-alchemy` opens an interactive session that feels like Claude Code. See the drawing in section 10 of the architecture.

**New dependency, approved:** `textual>=8.2,<9` (MIT). Check its current documentation before using an API; do not rely on memory.

## Screen

- Top: one status line with project, languages and file count, specs done, cost so far, agent.
- Middle: the conversation. User input, Markdown answers, tables and progress, newest at the bottom. It scrolls, and does not jump down while the user is reading further up.
- Bottom: the input box, always focused.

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
- Rough edges in the first version are fine. Do not build themes, settings, tabs or mouse features.

## Tests

Textual's `run_test` with a fake session: send a line, see the answer; complete a command; Ctrl+C with and without agents; 80 columns; untrusted markup. No screenshots in tests.

## Line budget

About 450 lines.

## Try it yourself

Open it in Windows Terminal in a new folder with COBOL files. Create the project, `/index`, `/status`, `/callers <program>`, resize the window, quit, open again.
