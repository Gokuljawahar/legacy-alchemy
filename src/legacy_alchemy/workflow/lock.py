"""One workflow at a time per project: an OS file lock.

`run` and `approve` hold `.legacy-alchemy/workflow.lock` while they work. The
lock is the operating system's (`msvcrt.locking` on Windows, `fcntl.flock`
elsewhere), so it goes away when the process ends, however it ends; a crash
never leaves a stale lock behind. A second process does not wait: it stops at
once with RunLocked.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

LOCK_FILE = "workflow.lock"
#: the locked byte, past the PID written at the start of the file, so other
#: processes can still read who holds the lock (Windows locks are mandatory)
_LOCKED_AT = 1 << 16


class RunLocked(RuntimeError):
    """Another `run` or `approve` is working on this project."""


def _holder(path: Path) -> str:
    try:
        pid = path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    return f" (process {pid})" if pid.isdigit() else ""


@contextmanager
def project_lock(legacy_dir: Path) -> Iterator[None]:
    path = legacy_dir / LOCK_FILE
    f = open(path, "a+b")  # noqa: SIM115 (held until the lock is released)
    try:
        try:
            if sys.platform == "win32":
                import msvcrt

                f.seek(_LOCKED_AT)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RunLocked(
                f"another `legacy-alchemy run` or `approve` is working on this "
                f"project{_holder(path)}. Wait for it to finish, then try again."
            ) from exc
        f.seek(0)
        f.truncate(0)
        f.write(str(os.getpid()).encode("ascii"))
        f.flush()
        try:
            yield
        finally:
            if sys.platform == "win32":
                import msvcrt

                f.seek(_LOCKED_AT)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
    finally:
        f.close()
