"""A coding agent writes specs through la_spec_next / la_spec_context /
la_spec_write, with the workflow's contracts, context and tables (prompt 02)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from legacy_alchemy import mcp_server as m
from legacy_alchemy.services.query import open_query
from legacy_alchemy.store import open_store
from legacy_alchemy.workflow import context as ctx
from legacy_alchemy.workflow.run import run_specs
from legacy_alchemy.workflow.runners import RunRequest

from .helpers import agents, good_spec, make_project, options

pytestmark = pytest.mark.slow

FILES = {
    "base.tl": "def b\n# 1\n",
    "a.tl": "def a\ncall b\n",
}


def _write(d: str, module: str, content: Any) -> dict[str, Any]:
    m.la_spec_context(d, module)
    return dict(json.loads(m.la_spec_write(d, module, json.dumps(content))))


def test_next_offers_modules_dependencies_first(tmp_path: Path) -> None:
    make_project(tmp_path, FILES)
    data = json.loads(m.la_spec_next(str(tmp_path)))
    assert data["next"] == ["base.tl", "a.tl"]
    assert data["remaining"] == 2


def test_context_is_the_input_a_run_gives_its_analyst(tmp_path: Path) -> None:
    legacy = make_project(tmp_path, FILES)
    out = json.loads(m.la_spec_context(str(tmp_path), "a.tl"))
    given = out["input"]
    with open_query(legacy) as graph:
        expected = ctx.analyst_input(graph, given["run_id"], "a.tl", unit=["a.tl"])
    assert given["files"] == expected.model_dump(mode="json")["files"]
    assert given["context"]["depends_on"] == ["base.tl"]
    assert given["context"]["rule_id_prefix"] == "BR-A-"
    assert "purpose" in out["output_schema"]["properties"]


def test_write_returns_the_contract_errors_naming_the_field(tmp_path: Path) -> None:
    make_project(tmp_path, FILES)
    bad = good_spec("a.tl")
    bad["rules"][0]["citations"][0]["end_line"] = 99
    del bad["purpose"]
    out = _write(str(tmp_path), "a.tl", bad)
    assert out["saved"] is False
    assert any(e.startswith("purpose") for e in out["errors"])
    with open_store(tmp_path / ".legacy-alchemy" / "state.db", backup=False) as s:
        assert s.specs.for_project(1) == []


def test_write_needs_a_context_first(tmp_path: Path) -> None:
    make_project(tmp_path, FILES)
    out = json.loads(m.la_spec_write(str(tmp_path), "a.tl", "{}"))
    assert "la_spec_context" in out["error"]


def test_a_written_spec_is_a_draft_that_the_next_run_reviews(tmp_path: Path) -> None:
    legacy = make_project(tmp_path, FILES)
    d = str(tmp_path)
    out = _write(d, "base.tl", good_spec("base.tl"))
    assert out["saved"] is True and out["rules"] == 1
    with open_store(legacy / "state.db", backup=False) as store:
        [spec] = store.specs.for_module(1, "base.tl")
        assert spec.status == "draft"
    assert json.loads(m.la_spec_next(d))["next"] == ["a.tl"]

    log: list[tuple[str, str]] = []
    opts, _ = options(legacy, agents(log=log))
    report = run_specs(opts)
    assert ("reviewer", "base.tl") in log
    assert ("analyst", "base.tl") not in log  # not written again
    assert report.modules["base.tl"]["status"] == "accepted"


def test_the_agent_learns_what_its_spec_leaves_out(tmp_path: Path) -> None:
    make_project(tmp_path, {"a.tl": "def a\ncall b\ndef b\n", "b.tl": "def c\n"})
    d = str(tmp_path)
    out = _write(d, "a.tl", good_spec("a.tl"))
    missed = [{"name": "a.b", "location": "a.tl:3-4", "does": []}]
    assert out["not_cited"] == missed
    [a, b] = json.loads(m.la_gaps(d))
    assert (a["state"], a["parts"], a["not_cited"]) == ("checked", 2, missed)
    assert (b["state"], b["not_cited"]) == ("no spec", [])
    assert [c["module"] for c in json.loads(m.la_gaps(d, "b.tl"))] == ["b.tl"]
    assert "error" in json.loads(m.la_gaps(d, "nowhere"))


def test_a_module_an_active_run_works_on_is_not_offered(tmp_path: Path) -> None:
    legacy = make_project(tmp_path, FILES)
    seen: list[list[str]] = []

    def analyst(module: str, request: RunRequest) -> None:
        seen.append(json.loads(m.la_spec_next(str(tmp_path)))["next"])

    opts, _ = options(legacy, agents(analyst=analyst))
    run_specs(opts)
    # while base.tl is being written, neither module is offered
    assert seen[0] == []
    # after the run, nothing is left to write
    assert json.loads(m.la_spec_next(str(tmp_path)))["next"] == []
