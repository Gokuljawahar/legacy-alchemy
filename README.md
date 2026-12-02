# legacy-alchemy

A CLI tool built with Python, [Click](https://click.palletsprojects.com/), and [Rich](https://rich.readthedocs.io/).

## Requirements

- Python 3.11+
- [uv](https://docs.astral.sh/uv/) (recommended) or pip

## Installation

### Development (editable install)

```bash
# with uv
uv venv && source .venv/bin/activate
uv pip install -e ".[dev]"

# with pip
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
```

## Usage

```bash
# Show help
legacy-alchemy --help

# Show version
legacy-alchemy --version

# Show tool info
legacy-alchemy info
```

## Development

```bash
# Run tests
pytest

# Lint
ruff check src tests

# Type-check
mypy src
```

The CLI `--help` output and the MCP tool list are snapshot-tested
(`tests/snapshots/`). If you change a command, option, help text or MCP tool on
purpose, the snapshot tests fail with a diff. Update the snapshots and commit
them with the change:

```bash
UPDATE_SNAPSHOTS=1 pytest tests/test_snapshots.py
```


## Project structure

```
.
├── src/
│   └── legacy_alchemy/
│       ├── __init__.py   # version
│       └── cli.py        # commands
├── tests/
│   └── test_cli.py
├── pyproject.toml
└── README.md
```

## Adding a new command

Open `src/legacy_alchemy/cli.py` and add a new function decorated with `@main.command()`:

```python
@main.command()
@click.argument("target")
def my_command(target: str) -> None:
    """Short description shown in --help."""
    console.print(f"Running on {target}")
```
