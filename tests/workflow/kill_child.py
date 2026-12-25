"""Runs the spec workflow with fake agents in a child process, for the
killed-process tests. Never starts a real agent.

    python kill_child.py LEGACY_DIR CALL_LOG MODE MODULE MARKER [MAX_CALLS]

MODE is `during` (the process dies inside MODULE's Analyst call), `after_save`
(it dies after MODULE's spec is saved and committed, before the checkpoint),
`every` (it dies inside every agent call, whatever the module) or `none`.
Other than in `every` the kill happens once: MARKER records that it did.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from legacy_alchemy.workflow.run import run_specs  # noqa: E402
from legacy_alchemy.workflow.runners import FakeRunner, RunRequest  # noqa: E402
from legacy_alchemy.workflow.stages.specs import Options  # noqa: E402
from tests.linelang import register_line_language  # noqa: E402
from tests.workflow.helpers import agents  # noqa: E402

register_line_language()

legacy_dir, call_log, mode, target, marker = sys.argv[1:6]
max_calls = int(sys.argv[6]) if len(sys.argv) > 6 else None
respond_default = agents()


def die_once() -> None:
    if not os.path.exists(marker):
        Path(marker).write_text("killed", encoding="utf-8")
        os._exit(9)


def respond(request: RunRequest) -> object:
    answer = respond_default(request)
    from tests.workflow.helpers import module_of

    module = module_of(request)
    with open(call_log, "a", encoding="utf-8") as f:
        f.write(f"{request.role} {module} {request.run_id}\n")
        f.flush()
        os.fsync(f.fileno())
    if mode == "every":
        os._exit(9)
    if mode == "during" and module == target and request.role == "analyst":
        die_once()
    return answer


def after_save(module: str, run_id: int) -> None:
    if mode == "after_save" and module == target:
        die_once()


report = run_specs(
    Options(
        legacy_dir=Path(legacy_dir),
        runner=FakeRunner(respond),
        workers=1,
        after_save=after_save,
        max_calls=max_calls,
    )
)
print(json.dumps({m: p["status"] for m, p in report.modules.items()}))
