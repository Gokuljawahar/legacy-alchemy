# 02d. Install into any coding agent

**Goal.** One command connects Legacy Alchemy to the coding agents a user already has: Claude Code, Codex, Antigravity, Kiro, Cursor and GitHub Copilot, as desktop apps and as command-line programs. Every one of them can then index a project and write draft specs through the `la_` tools, before the terminal session exists.

```
legacy-alchemy install                  # finds the agents, shows the changes, asks
legacy-alchemy install --agent codex    # only this one, without asking
legacy-alchemy uninstall
```

## Today

`install` knows Kiro only. Its paths, texts and output are written into `install.py`. There is no preview and no `uninstall`.

## The formats

Checked 2026-12-25 against the vendors' documentation and the installed programs (Claude Code 2.1, Codex 0.180, Antigravity CLI 1.5, Kiro CLI 3.8).

| Agent | MCP server | Instructions |
|---|---|---|
| Claude Code | `.mcp.json` | `.claude/skills/legacy-alchemy/SKILL.md` |
| Codex | `.codex/config.toml`, read only in trusted projects | `.agents/skills/legacy-alchemy/SKILL.md` |
| Antigravity | `.agents/mcp_config.json`, read only in trusted workspaces | `.agents/skills/legacy-alchemy/SKILL.md` |
| Kiro | `.kiro/settings/mcp.json` | `.kiro/steering/legacy-alchemy.md`, as today |
| Cursor | `.cursor/mcp.json` | `.agents/skills/legacy-alchemy/SKILL.md` |
| GitHub Copilot (VS Code and CLI) | `.mcp.json`, shared with Claude Code | `.github/skills/legacy-alchemy/SKILL.md` |

Cursor and Copilot are from the documentation only; neither was installed on the machine that checked the others. An app is found by its folder in the home folder, because it may not put a command on `PATH`.

## Steps

1. The agents differ only in data, so they are entries in `resources/agents.toml`, not classes. Prompt 07 adds the command that starts ACP to the same file.
2. The instructions become one Markdown file in `resources/`. The copy in `install.py` goes away.
3. Plan first, write after: every file is read and checked before the first one is written. `--dry-run` shows the plan and stops.
4. `uninstall` removes our server entry and our instructions, and nothing else. A file the user edited is kept unless `--force` is given. Instructions that another connected agent still uses stay.
5. Output as in `docs/design/README.md`: no boxes, no emoji. Each agent ends with the one thing the user has to do next.

## Take care

- Python can read TOML but not write it. Add or remove only our own table as text, then parse the result and compare: everything that is not ours must be equal to before. If it is not, stop and change nothing. This needs no new dependency.
- Never write outside the project. Global installation is not part of this prompt.
- Do not start an agent. `claude mcp get`, `codex mcp list` and similar commands do not call a model.

## Tests

Each agent: install, install again, uninstall. Other servers and comments survive. An unreadable file stops everything before the first write. Shared instructions stay while one agent needs them. No agent found. `--dry-run` writes nothing.

## Line budget

`src/` grows by at most 100 lines of Python.

## Try it yourself

In a new folder run `legacy-alchemy install`, open each agent there and ask: "Which legacy-alchemy tools do you have?" Then run `uninstall` and check with `git status` that nothing is left.
