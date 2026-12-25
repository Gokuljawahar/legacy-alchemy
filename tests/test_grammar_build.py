"""Building a grammar: `tree-sitter generate` runs once, and its output is
kept so a build on another system only compiles (prompt 02b, part A). No
network, no compiler: the external commands are recorded, not run."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from legacy_alchemy import grammars

SPEC = grammars.GrammarSpec("demo", "https://example.invalid/demo", "a" * 40)


@pytest.fixture
def commands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    monkeypatch.setenv("LEGACY_ALCHEMY_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(grammars, "_tree_sitter_cli", lambda: ["tree-sitter"])
    seen: list[list[str]] = []

    def run(cmd: list[str], cwd: Path | None = None, timeout: int = 0) -> None:
        seen.append(cmd)
        if cmd[:2] == ["git", "init"] and cwd is not None:  # the clone
            (cwd / ".git").mkdir()
            src = cwd / "src"
            src.mkdir()
            (src / "grammar.json").write_text(json.dumps({"name": "demo"}))
            (src / "node-types.json").write_text("[]")
        elif "generate" in cmd and cwd is not None:
            (cwd / "src" / "parser.c").write_text("/* generated */")
        elif "-shared" in cmd:
            Path(cmd[cmd.index("-o") + 1]).write_text("lib")

    monkeypatch.setattr(grammars, "_run", run)
    return seen


def test_the_generated_source_is_kept(commands: list[list[str]]) -> None:
    grammars.build(SPEC)
    assert any("generate" in c for c in commands)
    kept = grammars.grammar_dir(SPEC) / grammars.GENERATED_DIR / "parser.c"
    assert kept.read_text() == "/* generated */"


def test_a_kept_source_is_compiled_without_generating(
    commands: list[list[str]],
) -> None:
    generated = grammars.grammar_dir(SPEC) / grammars.GENERATED_DIR
    generated.mkdir(parents=True)
    (generated / "parser.c").write_text("/* from another system */")
    grammars.build(SPEC)
    assert not any("generate" in c for c in commands)
    assert any("-shared" in c for c in commands)
    assert grammars.is_built(SPEC)


def test_a_grammar_runs_on_other_processors(commands: list[list[str]]) -> None:
    """zig compiles for the processor of this machine unless told otherwise.
    Such a library crashes with "illegal instruction" on an older one."""
    grammars.build(SPEC)
    [compile_command] = [c for c in commands if "-shared" in c]
    assert "-mcpu=baseline" in compile_command
