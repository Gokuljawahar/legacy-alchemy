# Legacy Alchemy

Turn a legacy codebase into a queryable graph and source-cited, language-agnostic specs, using the coding agent you already have.

> **Status: early development.** Analysis and module specs work. Capability specs, planning and migration are designed but not built. See the [roadmap](docs/ROADMAP.md).

## How it works

1. Parsers extract programs, paragraphs, events, calls and data access. No model is involved.
2. The result becomes a code graph on your machine.
3. Your coding agent reads the graph through MCP and writes a spec for each module.
4. Legacy Alchemy rejects any business rule that does not cite source lines that exist.

There are no API keys and no telemetry. Source code is seen only by the agent you connect.

## Language support

| Language | State |
|---|---|
| PowerBuilder | working, covered by tests |
| COBOL | extraction query written, automated tests still needed |
| Python | working |
| Others in the [catalog](src/legacy_alchemy/languages/catalog.toml) | grammar listed, extraction query still needed. [Contributions welcome](CONTRIBUTING.md#add-a-language) |

## Try it

Requires Python 3.11+, [uv](https://docs.astral.sh/uv/) and git. Not on PyPI yet. Windows has known problems that are being fixed; Linux is recommended for now.

```bash
git clone https://github.com/Gokuljawahar/legacy-alchemy.git
cd legacy-alchemy
uv venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
uv pip install -e ".[dev]"

legacy-alchemy grammars build cobol      # once per machine; needs Node.js, several minutes and about 6 GB of free memory

cd /path/to/your/project
legacy-alchemy init
legacy-alchemy analyze ./src
legacy-alchemy ask "how is interest calculated?"
```

To connect Kiro, run `legacy-alchemy install`, restart its MCP servers, and ask: *"Write the legacy-alchemy specs for this project."* The entry runs `legacy-alchemy-mcp` from `PATH`; if Kiro cannot see your virtual environment, use `legacy-alchemy install --absolute-path`. Other agents can run the `legacy-alchemy-mcp` command as a stdio MCP server. Built-in setup for them is planned.

## Documentation

- [Architecture](docs/ARCHITECTURE.md)
- [Roadmap](docs/ROADMAP.md)
- [Contributing](CONTRIBUTING.md)
- [Security](SECURITY.md)

## License

[MIT](LICENSE). Grammars are fetched from their own repositories under their own licences, listed in the catalog.
