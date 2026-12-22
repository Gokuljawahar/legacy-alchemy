"""Regression test for initializing a project on a different Windows drive."""

from pathlib import Path
from unittest.mock import patch

from legacy_alchemy.init import run_init


def test_run_init_falls_back_to_abs_path_on_cross_drive(tmp_path: Path) -> None:
    target = tmp_path / "cross_drive_proj"
    target.mkdir()

    with patch(
        "legacy_alchemy.init.os.path.relpath",
        side_effect=ValueError("path is on mount 'C:', start on mount 'D:'"),
    ):
        run_init(str(target), name="demo", description="test", force=False)

    assert (target / ".legacy-alchemy" / "config.toml").is_file()
    assert (target / ".legacyignore").is_file()
