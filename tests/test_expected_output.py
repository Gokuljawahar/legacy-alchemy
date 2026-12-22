"""Committed expected output for the commands users and agents read.

`test_snapshots.py` pins the command surface (names, options, help text). This
file pins what the commands print for a known project. It exists because later
tasks change the data behind these commands (T8 moves `analyze` onto the new
builder and the `path::qualified_name` identity, T14 ports the agents, T17
rewrites `ask`), and those changes must show up as a diff someone reviews.

Only the volatile parts are normalised: the temp directory, timestamps and
trailing whitespace. Everything else is compared byte for byte.

Regenerate on purpose with:

    UPDATE_SNAPSHOTS=1 pytest tests/test_expected_output.py

then read the diff of `tests/expected/` and say in the commit message what
changed and why.
"""

from __future__ import annotations

import difflib
import json
import os
import re
from collections.abc import Callable
from pathlib import Path

import pytest
from click.testing import CliRunner

from legacy_alchemy import mcp_server as m
from legacy_alchemy.cli import main

EXPECTED = Path(__file__).parent / "expected"

_ISO = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:\+00:00|Z)?")
_HUMAN = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}(?::\d{2})?(?: UTC)?")


_UNDER_ROOT = re.compile(r"<ROOT>((?:\\\\|\\)[^\s\"']*)")


def normalise(text: str, root: Path) -> str:
    # Absolute paths are printed in the native form. On Windows that means
    # backslashes, and doubled backslashes inside JSON strings.
    text = text.replace(json.dumps(str(root))[1:-1], "<ROOT>")
    text = text.replace(str(root), "<ROOT>")
    text = _UNDER_ROOT.sub(
        lambda m: "<ROOT>" + m.group(1).replace("\\\\", "/").replace("\\", "/"), text
    )
    text = _ISO.sub("<TS>", text)
    text = _HUMAN.sub("<TS>", text)
    return "\n".join(line.rstrip() for line in text.rstrip().splitlines()) + "\n"


def cli(runner: CliRunner, *args: str) -> str:
    result = runner.invoke(main, list(args))
    return (
        f"$ legacy-alchemy {' '.join(args)}\n[exit {result.exit_code}]\n{result.output}"
    )


def mcp_json(text: str) -> str:
    return json.dumps(json.loads(text), indent=1, sort_keys=True, ensure_ascii=False)


CASES: dict[str, Callable[[CliRunner, Path], str]] = {
    "cli_info": lambda r, p: cli(r, "info"),
    "cli_status": lambda r, p: cli(r, "status"),
    "cli_search_models": lambda r, p: cli(r, "search", "models"),
    "cli_search_function_name": lambda r, p: cli(r, "search", "charge_payment"),
    "cli_search_miss": lambda r, p: cli(r, "search", "zzzqq"),
    "cli_spec_list": lambda r, p: cli(r, "spec", "list"),
    "cli_spec_show_models": lambda r, p: cli(r, "spec", "show", "models.py"),
    "cli_ask_multi_agent": lambda r, p: cli(
        r, "ask", "How do I modernise the payment module?", "--no-save"
    ),
    "cli_ask_max_roles": lambda r, p: cli(
        r,
        "ask",
        "api database security deployment testing",
        "--max-roles",
        "2",
        "--no-save",
    ),
    "cli_ask_single_role": lambda r, p: cli(
        r, "ask", "how is auth tested", "--role", "qa_engineer"
    ),
    "cli_ask_user_lookup": lambda r, p: cli(
        r, "ask", "who calls get_user?", "--role", "backend_engineer"
    ),
    "mcp_status": lambda r, p: mcp_json(m.la_status(str(p))),
    "mcp_graph_stats": lambda r, p: mcp_json(m.la_graph_stats(str(p))),
    "mcp_graph_query_service": lambda r, p: mcp_json(
        m.la_graph_query(str(p), "service.py")
    ),
    "mcp_graph_query_models": lambda r, p: mcp_json(
        m.la_graph_query(str(p), "models.py")
    ),
    "mcp_find_feature_user": lambda r, p: mcp_json(
        m.la_graph_find_feature(str(p), "user")
    ),
    "mcp_import_chain": lambda r, p: mcp_json(
        m.la_graph_import_chain(str(p), "service.py", "models.py")
    ),
    "mcp_search_models": lambda r, p: mcp_json(m.la_search(str(p), "models")),
    "mcp_cypher_files": lambda r, p: mcp_json(
        m.la_graph_cypher(
            str(p),
            "MATCH (f:File) RETURN f.path AS path, f.lines AS lines ORDER BY path",
        )
    ),
    "mcp_cypher_symbols": lambda r, p: mcp_json(
        m.la_graph_cypher(
            str(p),
            "MATCH (f:File)-[:DEFINES]->(s:Symbol) "
            "RETURN f.path AS path, s.name AS name, s.kind AS kind ORDER BY path, name",
        )
    ),
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_output_matches_committed_expected(
    name: str, analysed_project: Path, runner: CliRunner
) -> None:
    actual = normalise(CASES[name](runner, analysed_project), analysed_project)
    path = EXPECTED / f"{name}.txt"
    if os.environ.get("UPDATE_SNAPSHOTS"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(actual, encoding="utf-8", newline="\n")
        return
    assert path.exists(), f"missing {path.name}; run with UPDATE_SNAPSHOTS=1"
    expected = path.read_text(encoding="utf-8")
    if expected != actual:
        diff = "\n".join(
            difflib.unified_diff(
                expected.splitlines(),
                actual.splitlines(),
                fromfile=f"expected/{path.name}",
                tofile="actual",
                lineterm="",
            )
        )
        pytest.fail(
            f"Output of {name} changed.\nIf intended, run "
            "UPDATE_SNAPSHOTS=1 pytest tests/test_expected_output.py and explain the "
            f"change in the commit message.\n\n{diff}"
        )


def test_every_expected_file_has_a_case() -> None:
    on_disk = {p.stem for p in EXPECTED.glob("*.txt")}
    assert on_disk == set(CASES), on_disk ^ set(CASES)


def test_normalisation_leaves_no_machine_specific_text(
    analysed_project: Path, runner: CliRunner
) -> None:
    for name in sorted(CASES):
        text = normalise(CASES[name](runner, analysed_project), analysed_project)
        assert str(analysed_project) not in text, name
        assert "/tmp/" not in text and "/home/" not in text, name
