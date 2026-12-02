"""An analyze that crashed mid-stage must be finished by the next analyze.

Found by the close()-commit audit (a81eaa1 follow-up): a crash leaves the module
it was working on in status 'analyzing'. The next `analyze` only processed
'pending' modules, so that module stayed 'analyzing' for good while the
pipeline reported 'completed'. The crash is real here: a child process raises
inside the Archaeologist and exits, and only then is the state read.
"""

from __future__ import annotations

import sqlite3
import subprocess
import sys
from pathlib import Path

from click.testing import CliRunner

from legacy_alchemy.cli import main
from tests.conftest import MODELS_PY, SERVICE_PY, TEST_PY

CRASH_DURING_ARCHAEOLOGIST = """
import os, sys
from legacy_alchemy.agents import archaeologist
real = archaeologist._classify_tier
calls = {"n": 0}
def boom(*args, **kwargs):
    calls["n"] += 1
    if calls["n"] > 1:
        raise RuntimeError("injected crash")
    return real(*args, **kwargs)
archaeologist._classify_tier = boom
from click.testing import CliRunner
from legacy_alchemy.cli import main
os.chdir(sys.argv[1])
result = CliRunner().invoke(main, ["analyze", "src", "--force"])
sys.exit(3 if isinstance(result.exception, RuntimeError) else 0)
"""


def statuses(root: Path) -> dict[str, str]:
    c = sqlite3.connect(root / ".legacy-alchemy" / "state.db")
    try:
        return dict(c.execute("SELECT relative_path, status FROM modules"))
    finally:
        c.close()


def pipeline_status(root: Path) -> str:
    c = sqlite3.connect(root / ".legacy-alchemy" / "state.db")
    try:
        row = c.execute(
            "SELECT value FROM pipeline WHERE key='pipeline_status'"
        ).fetchone()
        return str(row[0])
    finally:
        c.close()


def crashed_project(tmp_path: Path) -> Path:
    src = tmp_path / "src"
    src.mkdir()
    for name, text in (
        ("service.py", SERVICE_PY),
        ("models.py", MODELS_PY),
        ("test_models.py", TEST_PY),
    ):
        (src / name).write_text(text)
    runner = CliRunner()
    import os

    cwd = os.getcwd()
    os.chdir(tmp_path)
    try:
        assert runner.invoke(main, ["init", "--name", "demo"]).exit_code == 0
        assert runner.invoke(main, ["analyze", "src"]).exit_code == 0
    finally:
        os.chdir(cwd)
    proc = subprocess.run(
        [sys.executable, "-c", CRASH_DURING_ARCHAEOLOGIST, str(tmp_path)],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 3, proc.stderr  # the injected crash happened
    return tmp_path


def test_a_crash_leaves_a_module_analyzing(tmp_path: Path) -> None:
    """Precondition for the fix below: what a crash leaves behind."""
    root = crashed_project(tmp_path)
    assert "analyzing" in statuses(root).values()
    assert pipeline_status(root) == "running"


def test_the_next_analyze_finishes_interrupted_modules(
    tmp_path: Path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    root = crashed_project(tmp_path)
    monkeypatch.chdir(root)
    result = CliRunner().invoke(main, ["analyze", "src"])
    assert result.exit_code == 0, result.output
    assert pipeline_status(root) == "completed"
    left = {p: s for p, s in statuses(root).items() if s != "analyzed"}
    assert left == {}, f"modules not finished after resuming: {left}"
