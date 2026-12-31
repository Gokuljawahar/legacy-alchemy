# Coding standards

Tools decide formatting, so reviews can focus on behaviour. CI runs `ruff check`, `ruff format --check`, `mypy --strict` on `src` and `pytest`.

## Python

- Python 3.11 syntax: `list[str]`, `X | None`, `Self`. Every module starts with `from __future__ import annotations`.
- Type every function in `src/`. Avoid `Any`; use it only at the edges, for example for parsed JSON. A `# type: ignore[code]` needs a reason.
- Use frozen dataclasses for data and `Protocol` for interfaces. Do not subclass only to share code.
- Prefer small, pure functions. Keep I/O at the edges.
- Use descriptive names. Avoid abbreviations unless they are normal in the domain (`jcl`, `dds`).
- Do not use mutable global state or do work at import time.
- Remove dead code. Do not comment it out.

## Comments and docstrings

- Explain **why**, not what. Write docstrings for public modules, classes and any function whose behaviour is not obvious.
- Keep comments true. Do not mention how the code was produced or what it used to be.

## Errors

- Catch specific exceptions. `except Exception` is only for boundaries, such as loading a plugin, and must report the error.
- Messages say what went wrong and what to do next. Users should not see a traceback for a mistake they can fix.
- Parsers never raise on bad input. They return diagnostics.

## Architecture

- CLI commands and MCP tools stay thin. Logic goes where both can call it.
- Only `store/` contains SQL, always with parameters. Schema changes are new migration files.
- No LLM SDK, no API keys and no network access, except for fetching grammars.
- Output must be deterministic: sort anything that comes from a set, dictionary merge or directory listing.
- An edge that may be wrong is `heuristic`; one that cannot be decided is `unresolved`.

## Files, paths and processes

- Pass `encoding="utf-8"`, and `newline="\n"` for generated files.
- Use `pathlib`. Store paths with `/`, relative to the source root.
- Resolve paths that come from a user or agent and check that they stay inside the allowed folder.
- Run subprocesses with a list of arguments, never `shell=True`.

## Tests

- Test behaviour through public functions. Name tests after what they prove: `test_call_through_reassigned_variable_is_unresolved`.
- A bug fix has a test that failed before it.
- Tests are independent, use `tmp_path`, and need no network or model.
- Do not use `sleep` to wait for something. Mark multi-process tests `slow`.
- Mock only what you cannot control. Prefer a real SQLite or Relate file to a mock.
- Work out expected results by hand. Do not copy them from the program's output.

## Dependencies

Every dependency is something users must trust and install. Propose it in an issue with the reason, licence, maintenance state and the alternative of doing without.

## Commits

Use `type: what changed` in the imperative, for example `fix: keep COPY line numbers`. Explain why in the body if it is not obvious.
