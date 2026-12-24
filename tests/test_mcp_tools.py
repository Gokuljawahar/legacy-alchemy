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
from tests.conftest import MODELS_TL, SERVICE_TL, TEST_TL


def _project(tmp_path: Path) -> str:
    src = tmp_path / "src"
    src.mkdir()
    (src / "service.tl").write_text(SERVICE_TL)
    (src / "models.tl").write_text(MODELS_TL)
    (src / "test_models.tl").write_text(TEST_TL)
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
    assert "error" in json.loads(m.la_graph_query(d, "a.tl"))
    assert "error" in json.loads(m.la_graph_cypher(d, "MATCH (n) RETURN n"))
    assert "error" in json.loads(m.la_graph_find_feature(d, "x"))


# --- la_init / la_analyze / la_status ---------------------------------------


def test_init_then_analyze_then_status(tmp_path: Path) -> None:
    d = _project(tmp_path)
    m.la_init(d, name="demo", description="d")
    assert (tmp_path / ".legacy-alchemy" / "config.toml").exists()
    m.la_analyze(d, source=str(tmp_path / "src"))
    status = json.loads(m.la_status(d))
    # analyze writes no spec; the agents do
    assert status["counts"]["missing"] == 3
    assert status["counts"]["accepted"] == 0
    assert {mod["path"] for mod in status["modules"]} == {
        "models.tl",
        "service.tl",
        "test_models.tl",
    }


def test_analyze_twice_parses_only_what_changed(tmp_path: Path) -> None:
    d = _analysed(tmp_path)
    out = json.loads(m.la_analyze(d, source=str(tmp_path / "src")))
    assert (out["parsed"], out["unchanged"]) == (0, 3)
    forced = json.loads(m.la_analyze(d, source=str(tmp_path / "src"), force=True))
    assert forced["parsed"] == 3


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
    (elsewhere / "src" / "only.tl").write_text("def only\n# 1\n")
    monkeypatch.chdir(elsewhere)
    m.la_analyze(d, source="src")
    status = json.loads(m.la_status(d))
    assert {mod["path"] for mod in status["modules"]} == {
        "models.tl",
        "service.tl",
        "test_models.tl",
    }
    assert json.loads(m.la_status(d))["source_root"] == str(tmp_path / "src")


def test_analyze_accepts_absolute_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    d = _project(tmp_path)
    m.la_init(d)
    monkeypatch.chdir(tmp_path.parent)
    m.la_analyze(d, source=str(tmp_path / "src"))
    assert len(json.loads(m.la_status(d))["modules"]) == 3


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
    assert m.la_spec_read(d, "models.tl") == "Spec 'models.tl' not found. Available: []"


def test_spec_next_queues_every_analysed_module(tmp_path: Path) -> None:
    d = _analysed(tmp_path)
    data = json.loads(m.la_spec_next(d))
    assert data["remaining"] == 3
    assert sorted(data["next"]) == ["models.tl", "service.tl", "test_models.tl"]
    # dependencies first: models.tl is imported by service.tl
    assert data["next"].index("models.tl") < data["next"].index("service.tl")


def test_spec_list_and_read_ignore_a_spec_file_on_disk(tmp_path: Path) -> None:
    """They read the specs tables (tests/workflow/test_spec_views.py); a
    Markdown file is output only."""
    d = _analysed(tmp_path)
    specs = tmp_path / ".legacy-alchemy" / "specs"
    specs.mkdir(exist_ok=True)
    (specs / "models.tl.md").write_text("# models\n")
    assert "error" in json.loads(m.la_spec_list(d))
    assert m.la_spec_read(d, "models.tl.md").startswith("Spec 'models.tl.md' not")


# --- graph tools -------------------------------------------------------------


def test_graph_stats(tmp_path: Path) -> None:
    d = _analysed(tmp_path)
    data = json.loads(m.la_graph_stats(d))
    assert data["stats"]["files"] == 3
    assert data["stats"]["dependencies"] == 1
    assert data["stats"]["languages"] == {"testlang": 3}
    assert data["top_hubs"] == [{"file": "models.tl", "imported_by": 1}]


def test_graph_query_uses_source_root_relative_paths(tmp_path: Path) -> None:
    """QUIRK: paths in the graph are relative to the directory given to
    `analyze` (here `src/`). The tool's docstring says to use the path "as shown
    in la_status (e.g. 'src/models.tl')", but la_status shows 'models.tl'."""
    d = _analysed(tmp_path)
    ok = json.loads(m.la_graph_query(d, "service.tl"))
    assert ok["file"] == "service.tl"
    assert ok["imports"] == ["models.tl"]
    prefixed = json.loads(m.la_graph_query(d, "src/service.tl"))
    assert prefixed["imports"] == [] and prefixed["used_by"] == []


def test_graph_query_direction(tmp_path: Path) -> None:
    d = _analysed(tmp_path)
    used_by = json.loads(m.la_graph_query(d, "models.tl", direction="used_by"))
    assert used_by["used_by"] == ["service.tl"]
    assert "imports" not in used_by
    imports = json.loads(m.la_graph_query(d, "service.tl", direction="imports"))
    assert "used_by" not in imports


def test_graph_find_feature(tmp_path: Path) -> None:
    d = _analysed(tmp_path)
    data = json.loads(m.la_graph_find_feature(d, "user"))
    assert data["keyword"] == "user"
    assert {(f["path"], f["symbol"]) for f in data["files"]} == {
        ("models.tl", "User"),
        ("service.tl", "get_user"),
    }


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
            params='{"p": "models.tl"}',
        )
    )
    assert out["rows"] == [{"lines": 4}]


# --- search and memory -------------------------------------------------------


def test_search(tmp_path: Path) -> None:
    d = _analysed(tmp_path)
    data = json.loads(m.la_search(d, "user"))
    assert data["query"] == "user"
    assert {r["match"] for r in data["results"]} == {"models.User", "service.get_user"}
    assert json.loads(m.la_search(d, "zzzqq"))["count"] == 0


def test_memory_roundtrip(tmp_path: Path) -> None:
    d = _analysed(tmp_path)
    assert m.la_memory_set(d, "k", "v", agent="a") == "Memory stored: k"
    assert json.loads(m.la_memory_get(d, "k")) == {"key": "k", "value": "v"}
    assert json.loads(m.la_memory_get(d, "absent")) == {"key": "absent", "value": None}
