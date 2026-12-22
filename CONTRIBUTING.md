# Contributing

Knowledge of a legacy language is as valuable here as Python. If you know COBOL, PowerBuilder, PL/SQL, VB6 or ABAP, a small sample with the correct answer is a real contribution.

## Setup

```bash
uv venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
uv pip install -e ".[dev]"

pytest                     # add -m "not slow" for a quick run
ruff check src tests
mypy src
```

Some tests skip until you run `legacy-alchemy grammars build powerbuilder`.

## Workflow

1. Pick an issue and comment on it. For anything larger than a small fix, agree on the approach there first.
2. Fork, and branch from `main`. One topic per pull request.
3. Add a test that fails without your change.
4. Open the pull request and fill in the template.

AI-assisted contributions are welcome. You are responsible for understanding and testing what you submit.

## Rules the design depends on

- Parsers and the resolver are deterministic: no model, network or file access.
- No LLM SDK and no API keys. Reasoning belongs to the user's agent.
- A guess is labelled `heuristic`. If several targets are equally likely, return `unresolved`. A missing edge is better than a wrong one.
- New dependencies need agreement in an issue.
- **Only submit code you have the right to share.** Never paste an employer's or client's source. Write a small synthetic sample instead.

See the [architecture](docs/ARCHITECTURE.md) for the reasons.

## Add a language

The parser layer is being unified (milestone M1), so the steps for tests will change. For now:

1. Find a tree-sitter grammar with a permissive licence. Check whether it is already in `src/legacy_alchemy/languages/catalog.toml`.
2. Add or update the catalog entry, with the grammar pinned to a commit.
3. Write `src/legacy_alchemy/languages/queries/<language>.scm`. The capture names are documented at the top of `src/legacy_alchemy/parsing.py`; `cobol.scm` is a good example.
4. Add tests modelled on `tests/test_powerbuilder.py`.

## Snapshots

CLI help, MCP tools and command output are compared with files in `tests/snapshots/` and `tests/expected/`. After an intended change:

```bash
UPDATE_SNAPSHOTS=1 pytest tests/test_snapshots.py tests/test_expected_output.py
```

Review the diff and explain it in the pull request.

## Conduct

Be respectful, assume good intent, and criticise code rather than people. Harassment is not tolerated. Report problems privately to the maintainer through their GitHub profile.
