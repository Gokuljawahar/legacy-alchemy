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
from tests.linelang import register_line_language  # noqa: E402

register_line_language()

SERVICE_TL = "def get_user\ncall User\n\ndef charge_payment\n"
MODELS_TL = "def User\n\ndef Order\n"
TEST_TL = "def test_x\n"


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
    (src / "service.tl").write_text(SERVICE_TL, encoding="utf-8", newline="\n")
    (src / "models.tl").write_text(MODELS_TL, encoding="utf-8", newline="\n")
    (src / "test_models.tl").write_text(TEST_TL, encoding="utf-8", newline="\n")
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
