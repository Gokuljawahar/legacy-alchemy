"""A small analysed project and fake agents for the workflow tests."""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from click.testing import CliRunner

from legacy_alchemy.cli import main
from legacy_alchemy.contracts.specs import module_key
from legacy_alchemy.workflow.runners import FakeRunner, RunRequest
from legacy_alchemy.workflow.specs import Options

#: base <- a ; c <-> d (a call cycle) <- e
FILES = {
    "base.py": "def b():\n    return 1\n",
    "a.py": "import base\n\n\ndef a():\n    return base.b()\n",
    "c.py": "import d\n\n\ndef c():\n    return d.d()\n",
    "d.py": "import c\n\n\ndef d():\n    return 2\n",
    "e.py": "import c\n\n\ndef e():\n    return c.c()\n",
}


def make_project(root: Path, files: Mapping[str, str] = FILES) -> Path:
    """`root` initialised and analysed; returns its .legacy-alchemy folder."""
    src = root / "src"
    src.mkdir(parents=True)
    for name, text in files.items():
        (src / name).parent.mkdir(parents=True, exist_ok=True)
        (src / name).write_text(text, encoding="utf-8", newline="\n")
    cwd = os.getcwd()
    os.chdir(root)
    try:
        runner = CliRunner()
        assert runner.invoke(main, ["init", "--name", "demo"]).exit_code == 0
        result = runner.invoke(main, ["analyze", "src"])
        assert result.exit_code == 0, result.output
    finally:
        os.chdir(cwd)
    return root / ".legacy-alchemy"


def payload(request: RunRequest) -> dict[str, Any]:
    """The JSON the prompt carries."""
    body = request.prompt.split("```json\n", 1)[1].rsplit("\n```", 1)[0]
    data: dict[str, Any] = json.loads(body)
    return data


def module_of(request: RunRequest) -> str:
    data = payload(request)
    return str(
        data["module_path"]
        if request.role == "analyst"
        else data["spec"]["module_path"]
    )


def good_spec(module: str) -> dict[str, Any]:
    return {
        "purpose": f"What {module} does.",
        "responsibilities": ["Returns a value"],
        "rules": [
            {
                "id": f"BR-{module_key(module)}-001",
                "title": "First line",
                "statement": "The first line is code.",
                "citations": [{"path": module, "start_line": 1, "end_line": 1}],
                "confidence": "high",
            }
        ],
        "inputs_outputs": "None.",
        "error_handling": "None.",
        "migration_notes": "None.",
    }


Respond = Callable[[RunRequest], Any]


def agents(
    analyst: Callable[[str, RunRequest], Any] | None = None,
    reviewer: Callable[[str, RunRequest], Any] | None = None,
    log: list[tuple[str, str]] | None = None,
) -> Respond:
    """A respond function: the Analyst writes `good_spec`, the Reviewer
    accepts, unless overridden for a module. Calls are appended to `log`."""

    def respond(request: RunRequest) -> Any:
        module = module_of(request)
        if log is not None:
            log.append((request.role, module))
        if request.role == "analyst":
            out = analyst(module, request) if analyst else None
            return out if out is not None else good_spec(module)
        out = reviewer(module, request) if reviewer else None
        return out if out is not None else {"verdict": "accept"}

    return respond


def options(
    legacy_dir: Path, respond: Respond, *, workers: int = 2, delay_s: float = 0.0
) -> tuple[Options, FakeRunner]:
    fake = FakeRunner(respond, delay_s=delay_s)
    return Options(legacy_dir=legacy_dir, runner=fake, workers=workers), fake
