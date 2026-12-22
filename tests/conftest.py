"""Shared fixtures for characterization tests (T3 onward)."""

from __future__ import annotations

from pathlib import Path

import pytest
import rich.console
from click.testing import CliRunner

# On Windows, Rich calls a console "legacy" when stdout is not a VT terminal. It
# then draws tables with different box characters and uses one column less.
# pytest captures stdout, so every Windows run looked legacy and the committed
# expected output (made on Linux) never matched. Pin the modern behaviour before
# the product modules create their module-level consoles.
rich.console.detect_legacy_windows = lambda: False

from legacy_alchemy.cli import main  # noqa: E402

SERVICE_PY = (
    "from models import User\n\n"
    "def get_user(uid):\n"
    "    return User()\n\n"
    "def charge_payment(amount):\n"
    "    return amount\n"
)
MODELS_PY = "class User:\n    pass\n\nclass Order:\n    pass\n"
TEST_PY = "def test_x():\n    pass\n"


@pytest.fixture(autouse=True)
def _wide_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep Rich tables and Click help from wrapping differently per machine."""
    monkeypatch.setenv("COLUMNS", "200")


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


@pytest.fixture
def initialised_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, runner: CliRunner
) -> Path:
    """A project root with `legacy-alchemy init` run and source in ./src."""
    src = tmp_path / "src"
    src.mkdir()
    (src / "service.py").write_text(SERVICE_PY, encoding="utf-8", newline="\n")
    (src / "models.py").write_text(MODELS_PY, encoding="utf-8", newline="\n")
    (src / "test_models.py").write_text(TEST_PY, encoding="utf-8", newline="\n")
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(main, ["init", "--name", "demo"])
    assert result.exit_code == 0, result.output
    return tmp_path


@pytest.fixture
def analysed_project(initialised_project: Path, runner: CliRunner) -> Path:
    """The same project after `legacy-alchemy analyze src`."""
    result = runner.invoke(main, ["analyze", "src"])
    assert result.exit_code == 0, result.output
    return initialised_project
