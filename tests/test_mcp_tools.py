"""Characterization tests for the 13 MCP tools, called as plain functions.

Each tool takes the project root as `directory` and returns a string (mostly
JSON). The tests pin response shapes and error strings so T7, T13 and T15, which
change the graph and add tools, cannot silently break existing callers.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from legacy_alchemy import mcp_server as m
from tests.conftest import MODELS_PY, SERVICE_PY, TEST_PY


def _project(tmp_path: Path) -> str:
    src = tmp_path / "src"
    src.mkdir()
    (src / "service.py").write_text(SERVICE_PY)
    (src / "models.py").write_text(MODELS_PY)
    (src / "test_models.py").write_text(TEST_PY)
    return str(tmp_path)


def _analysed(tmp_path: Path) -> str:
    d = _project(tmp_path)
    m.la_init(d)
    out = m.la_analyze(d, source=str(tmp_path / "src"))
    assert "Error" not in out, out
    return d


# --- before init / before analyze --------------------------------------------


def test_analyze_before_init(tmp_path: Path) -> None:
    out = m.la_analyze(str(tmp_path))
    assert out.startswith("Error:") and "not initialised" in out


def test_state_tools_before_analyze_report_missing_state(tmp_path: Path) -> None:
    d = str(tmp_path)
    assert json.loads(m.la_status(d)) == {
        "error": "No pipeline state found. Run la_analyze first."
    }
    assert "error" in json.loads(m.la_search(d, "x"))
    assert m.la_memory_get(d, "k").startswith("Error:")


def test_graph_tools_before_analyze_report_missing_graph(tmp_path: Path) -> None:
    d = str(tmp_path)
    assert json.loads(m.la_graph_stats(d)) == {
        "error": "No graph found. Run la_analyze first."
    }
    assert "error" in json.loads(m.la_graph_query(d, "a.py"))
    assert "error" in json.loads(m.la_graph_cypher(d, "MATCH (n) RETURN n"))
    assert "error" in json.loads(m.la_graph_find_feature(d, "x"))
    assert "error" in json.loads(m.la_graph_import_chain(d, "a.py", "b.py"))


# --- la_init / la_analyze / la_status ---------------------------------------


def test_init_then_analyze_then_status(tmp_path: Path) -> None:
    d = _project(tmp_path)
    m.la_init(d, name="demo", description="d")
    assert (tmp_path / ".legacy-alchemy" / "config.toml").exists()
    m.la_analyze(d, source=str(tmp_path / "src"))
    status = json.loads(m.la_status(d))
    assert status["pipeline_status"] == "completed"
    assert status["progress"]["total"] == 3
    # Since the merge of origin/main, analyze stops at "analyzed": specs are
    # written by the coding agent's model through la_spec_write.
    assert status["progress"]["analyzed"] == 3
    assert status["progress"]["spec_ready"] == 0
    assert {mod["path"] for mod in status["modules"]} == {
        "models.py",
        "service.py",
        "test_models.py",
    }


def test_analyze_twice_without_force_keeps_completed_state(tmp_path: Path) -> None:
    d = _analysed(tmp_path)
    out = m.la_analyze(d, source=str(tmp_path / "src"))
    assert "Error" not in out
    assert json.loads(m.la_status(d))["pipeline_status"] == "completed"


def test_analyze_resolves_relative_source_against_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A relative `source` is a sub-directory of `directory`, whatever the
    server process's working directory is. (Fixed after T3 pinned the old
    behaviour, which resolved it against the process cwd and so analysed the
    wrong tree when the MCP server ran from another directory.)"""
    d = _project(tmp_path)
    m.la_init(d)
    elsewhere = tmp_path / "elsewhere"
    (elsewhere / "src").mkdir(parents=True)
    (elsewhere / "src" / "only.py").write_text("def only():\n    return 1\n")
    monkeypatch.chdir(elsewhere)
    m.la_analyze(d, source="src")
    status = json.loads(m.la_status(d))
    assert {mod["path"] for mod in status["modules"]} == {
        "models.py",
        "service.py",
        "test_models.py",
    }
    assert json.loads(m.la_status(d))["source_root"] == str(tmp_path / "src")


def test_analyze_accepts_absolute_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    d = _project(tmp_path)
    m.la_init(d)
    monkeypatch.chdir(tmp_path.parent)
    m.la_analyze(d, source=str(tmp_path / "src"))
    assert json.loads(m.la_status(d))["progress"]["total"] == 3


def test_analyze_without_source_uses_directory(tmp_path: Path) -> None:
    d = _project(tmp_path)
    m.la_init(d)
    m.la_analyze(d)
    assert json.loads(m.la_status(d))["source_root"] == str(tmp_path)


# --- specs -------------------------------------------------------------------


def test_spec_list_before_any_spec_is_written(tmp_path: Path) -> None:
    d = _analysed(tmp_path)
    assert json.loads(m.la_spec_list(d)) == {
        "error": "No specs generated yet. Run la_analyze first."
    }
    assert (
        m.la_spec_read(d, "models.py") == "Spec 'models.py.md' not found. Available: []"
    )


def test_spec_next_queues_every_analysed_module(tmp_path: Path) -> None:
    d = _analysed(tmp_path)
    data = json.loads(m.la_spec_next(d))
    assert data["remaining"] == 3
    assert sorted(data["next"]) == ["models.py", "service.py", "test_models.py"]
    # dependencies first: models.py is imported by service.py
    assert data["next"].index("models.py") < data["next"].index("service.py")


def test_spec_list_and_read_a_spec_on_disk(tmp_path: Path) -> None:
    d = _analysed(tmp_path)
    specs = tmp_path / ".legacy-alchemy" / "specs"
    specs.mkdir(exist_ok=True)
    (specs / "models.py.md").write_text("# models\n")
    listing = json.loads(m.la_spec_list(d))
    assert listing["count"] == 1
    assert [s["name"] for s in listing["specs"]] == ["models.py.md"]
    assert m.la_spec_read(d, "models.py") == m.la_spec_read(d, "models.py.md")
    assert m.la_spec_read(d, "models.py").startswith("# models")
    out = m.la_spec_read(d, "nope")
    assert out.startswith("Spec 'nope.md' not found. Available:")
    assert "models.py.md" in out


# --- graph tools -------------------------------------------------------------


def test_graph_stats(tmp_path: Path) -> None:
    d = _analysed(tmp_path)
    data = json.loads(m.la_graph_stats(d))
    assert data["stats"]["files"] == 3
    assert data["stats"]["dependencies"] == 1
    assert data["stats"]["languages"] == {"python": 3}
    assert data["top_hubs"] == [{"file": "models.py", "imported_by": 1}]


def test_graph_query_uses_source_root_relative_paths(tmp_path: Path) -> None:
    """QUIRK: paths in the graph are relative to the directory given to
    `analyze` (here `src/`). The tool's docstring says to use the path "as shown
    in la_status (e.g. 'src/models.py')", but la_status shows 'models.py'."""
    d = _analysed(tmp_path)
    ok = json.loads(m.la_graph_query(d, "service.py"))
    assert ok["file"] == "service.py"
    assert ok["imports"] == ["models.py"]
    prefixed = json.loads(m.la_graph_query(d, "src/service.py"))
    assert prefixed["imports"] == [] and prefixed["used_by"] == []


def test_graph_query_direction(tmp_path: Path) -> None:
    d = _analysed(tmp_path)
    used_by = json.loads(m.la_graph_query(d, "models.py", direction="used_by"))
    assert used_by["used_by"] == ["service.py"]
    assert "imports" not in used_by
    imports = json.loads(m.la_graph_query(d, "service.py", direction="imports"))
    assert "used_by" not in imports


def test_graph_find_feature(tmp_path: Path) -> None:
    d = _analysed(tmp_path)
    data = json.loads(m.la_graph_find_feature(d, "user"))
    assert data["keyword"] == "user"
    assert {(f["path"], f["symbol"]) for f in data["files"]} == {
        ("models.py", "User"),
        ("service.py", "get_user"),
    }


def test_graph_import_chain(tmp_path: Path) -> None:
    """The reachable and unreachable responses have different shapes: only the
    reachable one carries `steps`."""
    d = _analysed(tmp_path)
    found = json.loads(m.la_graph_import_chain(d, "service.py", "models.py"))
    assert found == {
        "from": "service.py",
        "to": "models.py",
        "reachable": True,
        "steps": 1,
        "chain": ["service.py", "models.py"],
    }
    missing = json.loads(m.la_graph_import_chain(d, "models.py", "service.py"))
    assert missing == {
        "from": "models.py",
        "to": "service.py",
        "reachable": False,
        "chain": [],
    }


def test_graph_import_chain_with_src_prefixed_paths_is_unreachable(
    tmp_path: Path,
) -> None:
    """Same source-root quirk as la_graph_query: 'src/...' paths match nothing."""
    d = _analysed(tmp_path)
    out = json.loads(m.la_graph_import_chain(d, "src/service.py", "src/models.py"))
    assert out["reachable"] is False


def test_graph_cypher_read_and_write_rejected(tmp_path: Path) -> None:
    d = _analysed(tmp_path)
    ok = json.loads(m.la_graph_cypher(d, "MATCH (f:File) RETURN count(f) AS n"))
    assert ok == {"rows": [{"n": 3}], "count": 1}
    bad = json.loads(m.la_graph_cypher(d, "CREATE (:Hacked)"))
    assert "error" in bad
    after = json.loads(m.la_graph_cypher(d, "MATCH (h:Hacked) RETURN count(h) AS n"))
    assert after["rows"] == [{"n": 0}]


def test_graph_cypher_params(tmp_path: Path) -> None:
    d = _analysed(tmp_path)
    out = json.loads(
        m.la_graph_cypher(
            d,
            "MATCH (f:File {path: $p}) RETURN f.lines AS lines",
            params='{"p": "models.py"}',
        )
    )
    assert out["rows"] == [{"lines": 6}]


# --- search and memory -------------------------------------------------------


def test_search(tmp_path: Path) -> None:
    d = _analysed(tmp_path)
    data = json.loads(m.la_search(d, "models"))
    assert data["query"] == "models" and data["count"] == 3
    assert {r["relative_path"] for r in data["results"]} == {
        "models.py",
        "service.py",
        "test_models.py",
    }
    assert json.loads(m.la_search(d, "zzzqq"))["count"] == 0


def test_memory_roundtrip(tmp_path: Path) -> None:
    d = _analysed(tmp_path)
    assert m.la_memory_set(d, "k", "v", agent="a") == "Memory stored: k"
    assert json.loads(m.la_memory_get(d, "k")) == {"key": "k", "value": "v"}
    assert json.loads(m.la_memory_get(d, "absent")) == {"key": "absent", "value": None}
