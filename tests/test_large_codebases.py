"""scripts/large_codebases.py: downloading at a pinned commit (no network)."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).parents[1] / "scripts" / "large_codebases.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("large_codebases", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["large_codebases"] = module
    spec.loader.exec_module(module)
    return module


lc = _load()


def git(*args: str, cwd: Path) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture
def upstream(tmp_path: Path) -> tuple[Path, str, str]:
    """A local repository with two commits; returns (path, first, second)."""
    repo = tmp_path / "upstream"
    repo.mkdir()
    git("init", "-q", cwd=repo)
    git("config", "user.email", "t@example.invalid", cwd=repo)
    git("config", "user.name", "t", cwd=repo)
    git("config", "core.autocrlf", "false", cwd=repo)  # store the CRLF as written
    (repo / "PROG.cbl").write_bytes(b"       IDENTIFICATION DIVISION.\n")
    git("add", ".", cwd=repo)
    git("commit", "-q", "-m", "one", cwd=repo)
    first = git("rev-parse", "HEAD", cwd=repo)
    (repo / "OTHER.cbl").write_bytes(b"x\n")
    git("add", ".", cwd=repo)
    git("commit", "-q", "-m", "two", cwd=repo)
    return repo, first, git("rev-parse", "HEAD", cwd=repo)


def test_fetch_downloads_the_pinned_commit_without_line_ending_changes(
    tmp_path: Path, upstream: tuple[Path, str, str]
) -> None:
    repo, first, _ = upstream
    project = lc.Project("demo", repo.as_uri(), first, "cobol")
    folder = lc.fetch(project, tmp_path / "cache")
    assert git("rev-parse", "HEAD", cwd=folder) == first
    assert (folder / "PROG.cbl").read_bytes() == b"       IDENTIFICATION DIVISION.\n"
    assert not (folder / "OTHER.cbl").exists()
    assert not (tmp_path / "cache" / "demo.partial").exists()


def test_an_existing_folder_is_checked_not_changed(
    tmp_path: Path, upstream: tuple[Path, str, str]
) -> None:
    repo, first, second = upstream
    cache = tmp_path / "cache"
    lc.fetch(lc.Project("demo", repo.as_uri(), first, "cobol"), cache)
    (cache / "demo" / "PROG.cbl").write_bytes(b"edited locally\n")
    # same commit: accepted, and the local edit is left alone
    lc.fetch(lc.Project("demo", repo.as_uri(), first, "cobol"), cache)
    assert (cache / "demo" / "PROG.cbl").read_bytes() == b"edited locally\n"
    # another pinned commit: refused, nothing changed
    with pytest.raises(lc.FetchError, match="expected"):
        lc.fetch(lc.Project("demo", repo.as_uri(), second, "cobol"), cache)
    assert git("rev-parse", "HEAD", cwd=cache / "demo") == first


def test_a_failed_download_leaves_no_project_folder(tmp_path: Path) -> None:
    missing = (tmp_path / "nowhere").as_uri()
    with pytest.raises(lc.FetchError):
        lc.fetch(lc.Project("demo", missing, "0" * 40, "cobol"), tmp_path / "cache")
    assert not (tmp_path / "cache" / "demo").exists()


def test_projects_are_pinned_to_full_commits() -> None:
    assert lc.PROJECTS
    for p in lc.PROJECTS.values():
        assert len(p.commit) == 40 and all(c in "0123456789abcdef" for c in p.commit)


def _result(**over: object) -> dict[str, object]:
    r: dict[str, object] = {
        "project": "pfc-2025",
        "commit": "x",
        "main_files_by_status": {"parsed": 738, "partial": 17},
        "calls_connected": 7336,
        "reindex_parsed": 0,
        "reindex_identical": True,
        "seconds": 13.0,
        "reindex_seconds": 10.0,
        "peak_memory_mb": 144,
    }
    r.update(over)
    return r


BASE = {"pfc-2025": {"commit": "x", "main_files_parsed": 738, "calls_connected": 7336}}


def test_compare_passes_an_unchanged_result() -> None:
    assert lc.compare([_result()], BASE) == []
    assert lc.baseline_of([_result()]) == BASE


def test_compare_fails_on_fewer_parsed_files_or_connected_calls() -> None:
    worse = _result(main_files_by_status={"parsed": 737}, calls_connected=7000)
    problems = lc.compare([worse], BASE)
    assert len(problems) == 2 and all("baseline" in p for p in problems)


def test_compare_fails_when_the_second_run_parses_or_changes() -> None:
    assert lc.compare([_result(reindex_parsed=3)], BASE)
    assert lc.compare([_result(reindex_identical=False)], BASE)


def test_compare_fails_over_a_budget() -> None:
    (problem,) = lc.compare([_result(seconds=31.0)], BASE)
    assert "budget" in problem
