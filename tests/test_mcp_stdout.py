"""MCP tools must not write to stdout.

With the stdio transport, stdout is the JSON-RPC channel between Kiro and the
server: anything else written there can corrupt the protocol. Before this test,
`la_analyze` printed the pipeline's progress bar and summary table (about 400
characters) to stdout. Captured at the file-descriptor level, so output from
Rich consoles and subprocesses is caught too.
"""

from __future__ import annotations

import inspect
from pathlib import Path

import pytest

from legacy_alchemy import mcp_server as m
from tests.conftest import MODELS_PY, SERVICE_PY, TEST_PY

ALL_TOOLS = sorted(n for n in dir(m) if n.startswith("la_") and callable(getattr(m, n)))


def _project(tmp_path: Path) -> str:
    src = tmp_path / "src"
    src.mkdir()
    (src / "service.py").write_text(SERVICE_PY)
    (src / "models.py").write_text(MODELS_PY)
    (src / "test_models.py").write_text(TEST_PY)
    return str(tmp_path)


def _calls(d: str) -> list[tuple[str, dict[str, object]]]:
    """One call per tool, in an order where each has the state it needs."""
    return [
        ("la_init", {"name": "demo"}),
        ("la_analyze", {"source": "src"}),
        ("la_analyze", {"source": "src", "force": True}),
        ("la_status", {}),
        ("la_graph_stats", {}),
        ("la_graph_query", {"relative_path": "service.py"}),
        ("la_graph_symbols", {"relative_path": "service.py", "include_calls": True}),
        ("la_graph_cypher", {"statement": "MATCH (f:File) RETURN count(f) AS n"}),
        ("la_graph_find_feature", {"keyword": "user"}),
        ("la_graph_import_chain", {"from_path": "service.py", "to_path": "models.py"}),
        ("la_search", {"query": "models"}),
        ("la_memory_set", {"key": "k", "value": "v"}),
        ("la_memory_get", {"key": "k"}),
        ("la_read_source", {"relative_path": "service.py"}),
        ("la_spec_next", {}),
        ("la_spec_context", {"relative_path": "models.py"}),
        (
            "la_spec_write",
            {"relative_path": "models.py", "content": "# not a valid spec"},
        ),
        ("la_spec_list", {}),
        ("la_spec_read", {"spec_name": "models.py"}),
    ]


def test_every_tool_is_exercised() -> None:
    called = {name for name, _ in _calls("x")}
    assert called == set(ALL_TOOLS), set(ALL_TOOLS) ^ called


def test_no_tool_writes_to_stdout(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    d = _project(tmp_path)
    offenders: dict[str, int] = {}
    for name, kwargs in _calls(d):
        fn = getattr(m, name)
        assert "directory" in inspect.signature(fn).parameters
        capfd.readouterr()  # discard anything before this call
        result = fn(d, **kwargs)
        out = capfd.readouterr().out
        assert isinstance(result, str)
        if out:
            offenders[name] = len(out)
    assert offenders == {}, f"characters written to stdout per tool: {offenders}"
