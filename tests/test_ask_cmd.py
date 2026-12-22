"""Characterization tests for `legacy-alchemy ask`.

`ask` is the headline feature and had no tests. These pin current behaviour:
keyword routing, the 17 lenses (role agents before T14), spec saving. Later tasks change
the internals, so the observable behaviour is recorded here first.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from click.testing import CliRunner

from legacy_alchemy.cli import main

ROLE_IDS = [
    "api_designer",
    "backend_engineer",
    "business_analyst",
    "cloud_engineer",
    "data_engineer",
    "database_admin",
    "devops_engineer",
    "documentation_writer",
    "frontend_engineer",
    "ml_engineer",
    "performance_engineer",
    "platform_engineer",
    "qa_engineer",
    "security_engineer",
    "solution_architect",
    "sre",
    "tech_lead",
]


def test_list_roles_needs_no_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, runner: CliRunner
) -> None:
    """The `--list-roles` check runs before the init check."""
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(main, ["ask", "anything", "--list-roles"])
    assert result.exit_code == 0
    for role_id in ROLE_IDS:
        assert role_id in result.output, role_id


def test_ask_requires_init(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, runner: CliRunner
) -> None:
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(main, ["ask", "how does it work?"])
    assert "No legacy-alchemy project found" in result.output


def test_ask_before_analyze(initialised_project: Path, runner: CliRunner) -> None:
    result = runner.invoke(main, ["ask", "how does it work?"])
    assert result.exit_code == 0
    assert "No pipeline state found" in result.output


def test_ask_multi_agent_always_includes_tech_lead(
    analysed_project: Path, runner: CliRunner
) -> None:
    result = runner.invoke(
        main, ["ask", "How do I modernise the payment module?", "--no-save"]
    )
    assert result.exit_code == 0
    assert "Routing" in result.output
    assert "Topic: 'payment module'" in result.output
    assert "Tech Lead" in result.output


def test_ask_no_save_writes_no_topic_spec(
    analysed_project: Path, runner: CliRunner
) -> None:
    specs = analysed_project / ".legacy-alchemy" / "specs"
    before = sorted(p.name for p in specs.glob("*.md"))
    result = runner.invoke(main, ["ask", "payment flow", "--no-save"])
    assert result.exit_code == 0
    assert "Spec saved" not in result.output
    assert sorted(p.name for p in specs.glob("*.md")) == before


def test_ask_saves_topic_spec_by_default(
    analysed_project: Path, runner: CliRunner
) -> None:
    result = runner.invoke(main, ["ask", "payment flow"])
    assert result.exit_code == 0
    assert "Spec saved" in result.output
    saved = analysed_project / ".legacy-alchemy" / "specs" / "payment-flow.md"
    assert saved.exists()
    text = saved.read_text()
    assert text.startswith("# Legacy Alchemy Analysis: Payment Flow")
    assert "Tech Lead" in text


def test_ask_max_roles_limits_answer_but_not_routing_line(
    analysed_project: Path, runner: CliRunner
) -> None:
    """QUIRK: `--max-roles 2` limits the agents that answer, but the printed
    "Routing" summary comes from `describe_routing`, which always uses the
    default of 5. The two lists disagree."""
    result = runner.invoke(
        main,
        [
            "ask",
            "api database security deployment testing",
            "--max-roles",
            "2",
            "--no-save",
        ],
    )
    assert result.exit_code == 0
    lines = [ln for ln in result.output.splitlines() if "Agents:" in ln]
    routing_line, answer_line = lines[0], lines[1]
    assert routing_line.count(",") == 4  # five agents listed in the routing summary
    assert answer_line.count(",") == 1  # two agents actually ran


def test_ask_single_role(analysed_project: Path, runner: CliRunner) -> None:
    result = runner.invoke(main, ["ask", "how is auth tested", "--role", "qa_engineer"])
    assert result.exit_code == 0
    assert "Agent: QA Engineer" in result.output
    assert "test_models.py" in result.output


def test_ask_single_role_persists_finding_to_memory(
    analysed_project: Path, runner: CliRunner
) -> None:
    runner.invoke(main, ["ask", "how is auth tested", "--role", "qa_engineer"])
    from legacy_alchemy.store.progress import MigrationState

    state = MigrationState()
    state.load(analysed_project / ".legacy-alchemy")
    try:
        keys = list(state.memory_all())
    finally:
        state.close()
    assert any(k.startswith("qa_engineer:") for k in keys)


def test_ask_unknown_role_exits_nonzero(
    analysed_project: Path, runner: CliRunner
) -> None:
    """Scripts depend on the exit code. (Fixed after T3 pinned exit 0.)"""
    result = runner.invoke(main, ["ask", "q", "--role", "nope"])
    assert result.exit_code == 1
    assert "Unknown role" in result.output
    assert "--list-roles" in result.output


def test_ask_output_has_file_names_but_no_line_references(
    analysed_project: Path, runner: CliRunner
) -> None:
    """Gap from the Phase 1 analysis (R6.1): answers cite files, not lines.
    T17 changes this. When it does, update this test on purpose."""
    result = runner.invoke(main, ["ask", "how is auth tested", "--role", "qa_engineer"])
    assert "test_models.py" in result.output
    assert "test_models.py:" not in result.output
