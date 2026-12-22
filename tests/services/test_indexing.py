"""services/indexing.py: incremental (R2.5) and all-or-nothing (R2.6)."""

from __future__ import annotations

import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any, ClassVar

import pytest

from legacy_alchemy import grammars
from legacy_alchemy.core.model import Diagnostic, ParsedFile, Span, Unit
from legacy_alchemy.graph.resolver import resolve
from legacy_alchemy.parsers.languages.python import PythonParser
from legacy_alchemy.parsers.project import parse_project
from legacy_alchemy.parsers.registry import ParserRegistry
from legacy_alchemy.services.indexing import index_project
from legacy_alchemy.store import Store, open_store
from legacy_alchemy.store.models import DataStoreRef

FIXTURES = Path(__file__).parents[1] / "parsers" / "fixtures"

V1 = {
    "app/models.py": "def save():\n    return 1\n",
    "app/service.py": "from app.models import save\n\ndef run():\n    return save()\n",
    "app/__init__.py": "",
}


def write(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8", newline="\n")
    return root


def snapshot(store: Store, project_id: int) -> dict[str, Any]:
    """Everything indexing writes, in a comparable form."""
    files = store.files.for_project(project_id)
    entities = sorted(
        (e.node_id, e.kind, e.parent_id is not None, e.start_line, e.end_line)
        for f in files
        for e in store.entities.list_for_file(f.id)
    )
    edges = sorted(
        (
            e.kind,
            e.src_node_id,
            e.dst_node_id or "",
            e.dst_ref,
            e.line,
            e.resolution,
            e.reason,
            e.candidates,
            e.op or "",
        )
        for node_id, *_ in entities
        for e in store.edges.outgoing(project_id, node_id)
    )
    return {
        "files": [(f.path, f.sha256, f.parse_status) for f in files],
        "entities": entities,
        "edges": edges,
        "stores": store.data_stores.for_project(project_id),
    }


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "state.db"


@pytest.fixture
def store(db: Path) -> Iterator[Store]:
    s = open_store(db, backup=False)
    yield s
    s.close()


def _count_parses(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    seen: list[str] = []
    real = PythonParser.parse_file

    def counting(self: PythonParser, relative_path: str, source: str) -> ParsedFile:
        seen.append(relative_path)
        return real(self, relative_path, source)

    monkeypatch.setattr(PythonParser, "parse_file", counting)
    return seen


# --- what is written -------------------------------------------------------------


def test_first_run_stores_exactly_what_the_resolver_produced(
    tmp_path: Path, store: Store
) -> None:
    root = write(tmp_path / "src", V1)
    report = index_project(store, root)
    expected = resolve(parse_project(root.resolve()))
    snap = snapshot(store, report.project_id)
    assert [n for n, *_ in snap["entities"]] == sorted(
        n.node_id for n in expected.nodes
    )
    assert len(snap["edges"]) == len(expected.edges)
    assert report.parsed == ("app/__init__.py", "app/models.py", "app/service.py")
    assert report.reused == () and report.removed == ()
    call = [e for e in snap["edges"] if e[0] == "CALLS" and e[3] == "save"]
    assert [(c[2], c[5]) for c in call] == [("app/models.py::app.models.save", "exact")]


def test_the_index_is_committed(tmp_path: Path, db: Path) -> None:
    root = write(tmp_path / "src", V1)
    s = open_store(db, backup=False)
    pid = index_project(s, root).project_id
    expected = snapshot(s, pid)
    s.close()  # close() rolls back anything uncommitted
    with open_store(db, backup=False) as again:
        assert snapshot(again, pid) == expected


def test_module_dependencies_are_stored(tmp_path: Path, store: Store) -> None:
    root = write(tmp_path / "src", V1)
    pid = index_project(store, root).project_id
    internal = [
        (d.source_path, d.target_path, d.resolution)
        for d in store.dependencies.for_project(pid)
        if d.kind == "internal"
    ]
    assert internal == [("app/service.py", "app/models.py", "exact")]


# --- R2.5: incremental -------------------------------------------------------------


def test_second_run_parses_nothing_and_changes_nothing(
    tmp_path: Path, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = write(tmp_path / "src", V1)
    pid = index_project(store, root).project_id
    before = snapshot(store, pid)
    parses = _count_parses(monkeypatch)
    report = index_project(store, root)
    assert parses == [] and report.parsed == ()
    assert len(report.reused) == 3
    assert snapshot(store, pid) == before


def test_only_the_changed_file_is_parsed_and_edges_follow_it(
    tmp_path: Path, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = write(tmp_path / "src", V1)
    pid = index_project(store, root).project_id
    parses = _count_parses(monkeypatch)
    write(
        root,
        {
            "app/models.py": (
                "def save():\n    return 1\n\ndef delete():\n    return 2\n"
            ),
            "app/service.py": (
                "from app.models import delete\n\ndef run():\n    return delete()\n"
            ),
        },
    )
    report = index_project(store, root)
    assert sorted(parses) == ["app/models.py", "app/service.py"]
    assert report.reused == ("app/__init__.py",)
    targets = [
        e.dst_node_id
        for e in store.edges.outgoing(pid, "app/service.py::app.service.run")
    ]
    assert "app/models.py::app.models.delete" in targets


def test_an_unchanged_file_is_resolved_again_when_another_changes(
    tmp_path: Path, store: Store
) -> None:
    """service.py is not parsed, but its call target moves with models.py."""
    root = write(tmp_path / "src", V1)
    pid = index_project(store, root).project_id
    write(root, {"app/models.py": "def other():\n    return 0\n"})
    report = index_project(store, root)
    assert "app/service.py" in report.reused
    (call,) = [
        e
        for e in store.edges.outgoing(pid, "app/service.py::app.service.run")
        if e.kind == "CALLS"
    ]
    assert call.resolution == "unresolved"


def test_a_removed_file_is_dropped_with_its_entities(
    tmp_path: Path, store: Store
) -> None:
    root = write(tmp_path / "src", V1)
    pid = index_project(store, root).project_id
    (root / "app" / "service.py").unlink()
    report = index_project(store, root)
    assert report.removed == ("app/service.py",)
    assert store.files.get(pid, "app/service.py") is None
    assert store.entities.get_by_node_id(pid, "app/service.py::app.service") is None


def test_a_new_parser_version_parses_again(
    tmp_path: Path, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = write(tmp_path / "src", V1)
    index_project(store, root)
    monkeypatch.setattr(PythonParser, "version", "999")
    parses = _count_parses(monkeypatch)
    assert len(index_project(store, root).parsed) == 3
    assert len(parses) == 3


class _Flaky:
    """A parser whose grammar may be missing."""

    language: ClassVar[str] = "flaky"
    extensions: ClassVar[tuple[str, ...]] = (".fk",)
    version: ClassVar[str] = "1"
    available = False

    def parse_file(self, relative_path: str, source: str) -> ParsedFile:
        lines = source.count("\n") + 1
        module = Unit("module", "m", relative_path, Span(relative_path, 1, lines), None)
        if not self.available:
            return ParsedFile(
                relative_path,
                "flaky",
                lines,
                entities=(module,),
                diagnostics=(Diagnostic(relative_path, None, "grammar not built"),),
            )
        return ParsedFile(relative_path, "flaky", lines, entities=(module,))


def test_a_result_from_a_missing_grammar_is_not_cached(
    tmp_path: Path, store: Store
) -> None:
    root = write(tmp_path / "src", {"x.fk": "anything\n"})
    flaky = _Flaky()
    reg = ParserRegistry(package=None, entry_point_group=None)
    reg.add(flaky)
    pid = index_project(store, root, registry=reg).project_id
    assert store.files.get(pid, "x.fk").parse_status == "partial"  # type: ignore[union-attr]
    flaky.available = True
    report = index_project(store, root, registry=reg)
    assert report.parsed == ("x.fk",), "parsed again once the grammar exists"
    assert store.files.get(pid, "x.fk").parse_status == "parsed"  # type: ignore[union-attr]
    assert index_project(store, root, registry=reg).reused == ("x.fk",)


# --- R2.6: all or nothing ----------------------------------------------------------


def test_an_error_while_writing_leaves_the_old_index(
    tmp_path: Path, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = write(tmp_path / "src", V1)
    pid = index_project(store, root).project_id
    before = snapshot(store, pid)
    (root / "app" / "service.py").unlink()
    write(root, {"app/new.py": "def f():\n    return 1\n"})

    def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("disk full")

    monkeypatch.setattr(type(store.edges), "replace_all", boom)
    with pytest.raises(RuntimeError, match="disk full"):
        index_project(store, root)
    assert snapshot(store, pid) == before


_CHILD = """\
import sys, time
from pathlib import Path
from legacy_alchemy.store import open_store
from legacy_alchemy.services.indexing import index_project

db, root, stop_at, marker = sys.argv[1:]

def on_stage(stage):
    if stage == stop_at:
        Path(marker).write_text(stage, encoding="utf-8")
        time.sleep(120)  # killed here by the test

index_project(open_store(db, backup=False), Path(root), on_stage=on_stage)
"""


def _kill_at(db: Path, root: Path, stage: str, tmp_path: Path) -> None:
    marker = tmp_path / f"reached-{stage}"
    proc = subprocess.Popen(
        [sys.executable, "-c", _CHILD, str(db), str(root), stage, str(marker)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        deadline = time.monotonic() + 60
        while not marker.exists():
            if proc.poll() is not None:
                _, err = proc.communicate()
                raise AssertionError(f"child exited early: {err.decode()}")
            if time.monotonic() > deadline:
                raise AssertionError("child never reached the stage")
            time.sleep(0.05)
    finally:
        proc.kill()  # SIGKILL / TerminateProcess: no cleanup runs
        proc.communicate()


def _scenario(tmp_path: Path) -> tuple[Path, Path, dict[str, Any], dict[str, Any]]:
    """An indexed v1, a v2 tree, and the snapshots of a clean v1 and v2 index."""
    root = write(tmp_path / "src", V1)
    db = tmp_path / "state.db"
    with open_store(db, backup=False) as s:
        pid = index_project(s, root).project_id
        old = snapshot(s, pid)
    (root / "app" / "service.py").unlink()
    write(
        root,
        {
            "app/models.py": "def delete():\n    return 2\n",
            "app/jobs.py": (
                "from app.models import delete\n\ndef nightly():\n    return delete()\n"
            ),
        },
    )
    with open_store(tmp_path / "reference.db", backup=False) as ref:
        new = snapshot(ref, index_project(ref, root).project_id)
    assert old != new
    return db, root, old, new


@pytest.mark.slow
def test_killed_before_commit_keeps_the_complete_old_index(tmp_path: Path) -> None:
    db, root, old, _ = _scenario(tmp_path)
    _kill_at(db, root, "written", tmp_path)  # every row written, not committed
    with open_store(db, backup=False) as s:
        assert snapshot(s, 1) == old


@pytest.mark.slow
def test_killed_after_commit_has_the_complete_new_index(tmp_path: Path) -> None:
    db, root, _, new = _scenario(tmp_path)
    _kill_at(db, root, "committed", tmp_path)
    with open_store(db, backup=False) as s:
        assert snapshot(s, 1) == new


# --- legacy languages end to end ---------------------------------------------------


def _cobol_built() -> bool:
    return grammars.is_built(grammars.catalog().grammars["cobol"])


@pytest.mark.skipif(
    not _cobol_built(), reason="run `legacy-alchemy grammars build cobol`"
)
def test_cobol_includes_and_accesses_reach_the_store(
    tmp_path: Path, store: Store
) -> None:
    root = tmp_path / "src"
    root.mkdir()
    (root / "basic.cbl").write_bytes((FIXTURES / "cobol" / "basic.cbl").read_bytes())
    write(root, {"CVACT01Y.cpy": "       01  ACCT-REC PIC X.\n"})
    pid = index_project(store, root).project_id

    (inc,) = store.edges.outgoing(pid, "basic.cbl::CBACT01C", "INCLUDES")[:1]
    assert (inc.dst_node_id, inc.resolution) == ("CVACT01Y.cpy::CVACT01Y", "exact")

    account = store.edges.accessing(pid, DataStoreRef("table", "ACCOUNT", "PROD"))
    assert [(e.op, e.resolution) for e in account] == [("read", "exact")]
    via_variable = [
        e
        for e in store.edges.accessing(pid, DataStoreRef("file", "ACCTDAT"))
        if e.dst_ref == "WS-FILE"
    ]
    assert [(e.resolution, e.reason) for e in via_variable] == [
        ("heuristic", "constant-variable")
    ]
    para = store.entities.get_by_node_id(
        pid, "basic.cbl::CBACT01C.0000-MAIN.0000-START"
    )
    assert para is not None and para.kind == "paragraph"
