# Legacy Alchemy

Turn a legacy codebase into a queryable graph and source-cited, language-agnostic specs, using the coding agent you already have.

> **Status: early development.** Analysis and module specs work. Capability specs, planning and migration are designed but not built. See the [roadmap](docs/ROADMAP.md).

## How it works

1. Parsers extract programs, paragraphs, events, calls and data access. No model is involved.
2. The facts and relationships become a Relate graph on your machine.
3. SQLite records agent runs, decisions, approvals and modernization progress, tied to the Relate generation used.
4. Your coding agent reads the graph and relevant history through MCP and writes a spec for each module.
5. Legacy Alchemy rejects any business rule that does not cite source lines that exist.

There are no API keys and no telemetry. Source code is seen only by the agent you connect.

## Language support

| Language | State |
|---|---|
| PowerBuilder | units, calls and data access are in the graph. 738 of 755 files of a large open-source library are read completely |
| COBOL | units, calls, copybook includes and data access are in the graph. Many real programs are read only in part, and the tool says which; copybooks are not parsed yet |
| JCL | jobs, procedures and steps are indexed; `EXEC PGM=X` connects a step to the COBOL program X, and DD statements give datasets read or written. Experimental |
| PL/SQL | packages, procedures, functions, triggers and table access are in the graph. Calls are read but not yet connected. Experimental |
| VB6 | forms, controls, procedures, functions and properties are in the graph. Calls are read but not yet connected. Experimental |
| RPG with CL and DDS, PL/I | a [language folder](src/legacy_alchemy/languages) with its grammar; the extraction query is still needed. [Contributions welcome](CONTRIBUTING.md#add-a-language) |

Only legacy languages are parsed. Python files are not indexed, and `index` says that they are not a legacy language. What is known about other legacy languages, such as ABAP, Delphi or Natural, is in [docs/LANGUAGES.md](docs/LANGUAGES.md).

## Try it

Requires Python 3.11+, [uv](https://docs.astral.sh/uv/) and git. Not on PyPI yet.

```bash
git clone https://github.com/Gokuljawahar/legacy-alchemy.git
cd legacy-alchemy
uv venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
uv pip install -e ".[dev]"

legacy-alchemy grammars build cobol      # once per machine; needs Node.js, about 6 GB of free memory and 20+ minutes

cd /path/to/your/project
legacy-alchemy                           # opens the session and offers to create a project
```

In the session, `/` lists the commands:

```
/index src              read the source code
/callers INTCALC        who calls it; /callees and /impact work the same way
/specs src/billing      agents write and review specs; it says what that takes and asks first
/gaps                   the code that no business rule mentions
/status                 where every module stands
/approve                look at the finished specs and accept them
```

You can keep working while agents run. Ctrl+C stops them, `/continue` goes on later, and Ctrl+D leaves. Asking questions in plain language is the next step and not built yet.

## Commands for scripts

```bash
legacy-alchemy init
legacy-alchemy index ./src
legacy-alchemy run --yes
legacy-alchemy approve --author NAME --reason "..."
legacy-alchemy search interest
```

`index` (also called `analyze`) calls no model. It reports the files, languages, units and calls it found, and the files it could not fully parse. `legacy-alchemy run` then writes and reviews a spec for every module with your own Claude Code (read-only, it asks before starting), and `legacy-alchemy approve` approves the result. `status`, `spec list` and `spec show` show what the agents wrote.


### Connect your coding agent

```bash
legacy-alchemy install                 # finds your agents, shows the changes, asks
legacy-alchemy install --agent codex   # or name it
legacy-alchemy uninstall               # removes what install added
```

| Agent | Name | Works in |
|---|---|---|
| Kiro | `kiro` | the Kiro app and `kiro-cli` |
| Cursor | `cursor` | the Cursor app |
| GitHub Copilot | `copilot` | VS Code and the Copilot CLI |
| Antigravity | `antigravity` | the Antigravity app and `agy` |
| Claude Code | `claude-code` | terminal, desktop and IDE extensions |
| Codex | `codex` | the Codex CLI and app |

Then open the agent in your project and ask: *"Write the legacy-alchemy specs for this project."* It writes drafts; reviewing them with `legacy-alchemy run` needs Claude Code for now.

`install` only writes files inside the project, and `--dry-run` shows them first. The agents start `legacy-alchemy-mcp` from `PATH`; if they cannot see your virtual environment, add `--absolute-path`. Any other agent can run `legacy-alchemy-mcp` as a stdio MCP server.

## Contribute

The goal is to help modernize legacy code everywhere, and that takes people who know these languages. AI-assisted contributions are welcome.

1. Read the [contributing guide](CONTRIBUTING.md).
2. Pick a [good first issue](https://github.com/Gokuljawahar/legacy-alchemy/labels/good%20first%20issue) or [help wanted](https://github.com/Gokuljawahar/legacy-alchemy/labels/help%20wanted) issue and comment on it.
3. Start your coding agent in the repository. It will find the rules in [AGENTS.md](AGENTS.md).

Questions go to [Discussions](https://github.com/Gokuljawahar/legacy-alchemy/discussions).

## Documentation

- [Architecture](docs/ARCHITECTURE.md)
- [Roadmap](docs/ROADMAP.md)
- [Coding standards](docs/CODING_STANDARDS.md) and [AI policy](AI_POLICY.md)
- [Governance](GOVERNANCE.md) and [maintainer guide](docs/MAINTAINING.md)
- [Security](SECURITY.md)

## License

[MIT](LICENSE). Grammars are fetched from their own repositories under their own licences, pinned in each language's `language.toml`.
