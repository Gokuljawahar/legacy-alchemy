"""What the agents wrote is what `status`, `spec ...` and the MCP tools show
(prompt 01): they read the specs tables, not the old Markdown files."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from legacy_alchemy import mcp_server as m
from legacy_alchemy.cli import main
from legacy_alchemy.services import specs as views
from legacy_alchemy.store import open_store
from legacy_alchemy.workflow.runners import RunRequest
from legacy_alchemy.workflow.specs import approve_specs, run_specs

from .helpers import agents, make_project, options

pytestmark = pytest.mark.slow

FILES = {
    "base.tl": "def b\n# 1\n",
    "a.tl": "def a\ncall b\n",
}


def _cli(root: Path, *args: str) -> str:
    import os

    cwd = os.getcwd()
    os.chdir(root)
    try:
        result = CliRunner().invoke(main, list(args))
    finally:
        os.chdir(cwd)
    assert result.exit_code == 0, result.output
    return result.output


def _approved(tmp_path: Path) -> Path:
    legacy = make_project(tmp_path, FILES)
    opts, _ = options(legacy, agents())
    run_specs(opts)
    approve_specs(opts, approve=True, author="ann", reason="fine")
    return legacy


def test_an_approved_run_shows_in_every_view(tmp_path: Path) -> None:
    legacy = _approved(tmp_path)
    listing = _cli(tmp_path, "spec", "list")
    assert "No specs generated yet" not in listing
    assert "a.tl" in listing and "base.tl" in listing
    shown = _cli(tmp_path, "spec", "show", "a.tl")
    assert "BR-A-001" in shown and "a.tl:1-1" in shown and "high" in shown
    assert "accepted" in _cli(tmp_path, "status")

    d = str(tmp_path)
    status = json.loads(m.la_status(d))
    assert status["counts"]["accepted"] == 2
    assert {s["module"] for s in json.loads(m.la_spec_list(d))["specs"]} == {
        "a.tl",
        "base.tl",
    }
    text = m.la_spec_read(d, "a.tl")
    assert "BR-A-001" in text and "a.tl:1-1" in text
    # written on approval, output only
    assert (legacy / "specs" / "a.tl.md").read_text(encoding="utf-8") == text


def test_export_writes_from_the_tables(tmp_path: Path) -> None:
    legacy = _approved(tmp_path)
    for f in (legacy / "specs").glob("*.md"):
        f.unlink()  # export must not copy files
    out = tmp_path / "out"
    _cli(tmp_path, "spec", "export", str(out))
    assert sorted(p.name for p in out.glob("*.md")) == ["a.tl.md", "base.tl.md"]


def test_status_tells_the_states_apart(tmp_path: Path) -> None:
    files = {
        "ok.tl": "def ok\n# 1\n",
        "bad.tl": "def bad\n# 2\n",
    }
    legacy = make_project(tmp_path, files)

    def reviewer(module: str, request: RunRequest) -> object:
        if module == "bad.tl":
            return {
                "verdict": "reject",
                "findings": [{"field": "purpose", "problem": "wrong"}],
            }
        return None

    opts, _ = options(legacy, agents(reviewer=reviewer))
    run_specs(opts)
    (tmp_path / "src" / "new.tl").write_text("def new\n# 3\n")
    _cli(tmp_path, "analyze", "src", "--force")
    with views.open_specs(legacy) as v:
        by = {s.module_path: s for s in v.overview()}
        counts = v.counts()
    assert by["ok.tl"].state == "waiting for approval"
    assert by["bad.tl"].state == "needs a human"
    assert by["bad.tl"].findings == ("purpose: wrong",)
    assert by["new.tl"].state == "missing"
    assert counts["missing"] == 1
    out = _cli(tmp_path, "status")
    for word in ("waiting for approval", "needs a human", "missing"):
        assert word in out


def test_current_spec_is_the_newest_attempt(tmp_path: Path) -> None:
    legacy = _approved(tmp_path)
    with views.open_specs(legacy) as v:
        assert {s.state for s in v.overview()} == {"accepted"}
    (tmp_path / "src" / "a.tl").write_text("def a\n# 9\n")
    opts, _ = options(legacy, agents(reviewer=lambda m, r: {"verdict": "reject"}))
    with open_store(legacy / "state.db", backup=False) as store:
        spec = store.specs.for_module(1, "a.tl")[-1]
        store.begin_write()
        store.specs.set_status(spec.id, "stale")
        store.commit()
    with views.open_specs(legacy) as v:
        assert {s.module_path: s.state for s in v.overview()}["a.tl"] == "stale"
    run_specs(opts)  # rewritten: a new attempt, rejected by the reviewer
    with views.open_specs(legacy) as v:
        a = {s.module_path: s for s in v.overview()}["a.tl"]
    assert a.state != "stale" and a.spec_id != spec.id


def test_same_file_name_in_two_folders_does_not_collide(tmp_path: Path) -> None:
    files = {
        "x/util.tl": "def u\n# 1\n",
        "y/util.tl": "def v\n# 2\n",
    }
    legacy = make_project(tmp_path, files)
    opts, _ = options(legacy, agents())
    run_specs(opts)
    approve_specs(opts, approve=True, author="ann", reason="fine")
    names = sorted(p.name for p in (legacy / "specs").glob("*.md"))
    assert names == ["x__util.tl.md", "y__util.tl.md"]


def test_an_old_spec_file_is_moved_not_deleted(tmp_path: Path) -> None:
    legacy = make_project(tmp_path, FILES)
    (legacy / "specs").mkdir(exist_ok=True)
    (legacy / "specs" / "a.tl.md").write_text("# old\n", encoding="utf-8")
    opts, _ = options(legacy, agents())
    run_specs(opts)
    approve_specs(opts, approve=True, author="ann", reason="fine")
    assert (legacy / "specs" / "old" / "a.tl.md").read_text(encoding="utf-8") == (
        "# old\n"
    )
    assert "BR-A-001" in (legacy / "specs" / "a.tl.md").read_text(encoding="utf-8")


def test_approval_holds_when_the_file_cannot_be_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    legacy = make_project(tmp_path, FILES)
    opts, _ = options(legacy, agents())
    run_specs(opts)

    def fail(*_: object, **__: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(views.Path, "write_text", fail)
    report = approve_specs(opts, approve=True, author="ann", reason="fine")
    assert report.approval is not None
    assert any("disk full" in e for e in report.approval["write_errors"])
    with open_store(legacy / "state.db", backup=False) as store:
        assert {s.status for s in store.specs.for_project(1)} == {"approved"}


def test_search_finds_spec_purposes_and_rule_statements(tmp_path: Path) -> None:
    legacy = _approved(tmp_path)
    with views.open_specs(legacy) as v:
        hits = v.search("first line is code")
        assert {(h["kind"], h["where"]) for h in hits} == {
            ("rule", "a.tl BR-A-001"),
            ("rule", "base.tl BR-BASE-001"),
        }
        assert [h["where"] for h in v.search("what base.tl does")] == ["base.tl"]
    out = " ".join(_cli(tmp_path, "search", "first line").split())
    assert "a.tl BR-A-001" in out
