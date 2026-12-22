"""Analyst and Reviewer contracts (platform-v1 task 15, R5.1, R6.4, R6.5)."""

from __future__ import annotations

import json
from typing import Any

import pytest

from legacy_alchemy.contracts.specs import (
    AnalystContent,
    AnalystInput,
    AnalystOutput,
    ContractError,
    ReviewerInput,
    ReviewerOutput,
    RunCost,
    check_spec,
    cited_files,
    module_key,
    parse,
    validate_review,
    validate_spec,
)

MOD = "a" * 64
COPY = "b" * 64

GIVEN = AnalystInput(
    run_id=7,
    module_path="CBACT04C.cbl",
    language="cobol",
    files=(
        {"path": "CBACT04C.cbl", "sha256": MOD, "lines": 500},
        {"path": "CVTRA01Y.cpy", "sha256": COPY, "lines": 40},
    ),
)


def rule(**over: Any) -> dict[str, Any]:
    r: dict[str, Any] = {
        "id": "BR-CBACT04C-003",
        "title": "Default interest group",
        "statement": "When no rate exists for the group, DEFAULT applies.",
        "citations": [{"path": "CBACT04C.cbl", "start_line": 415, "end_line": 440}],
        "confidence": "high",
    }
    r.update(over)
    return r


def spec(**over: Any) -> dict[str, Any]:
    s: dict[str, Any] = {
        "purpose": "Computes monthly interest.",
        "responsibilities": ["Reads the category balance file"],
        "rules": [rule()],
        "inputs_outputs": "TCATBAL file in, transactions out.",
        "error_handling": "Abends on file errors.",
        "migration_notes": "Uses COMP-3 fields.",
    }
    s.update(over)
    return s


def errors_of(data: dict[str, Any], given: AnalystInput = GIVEN) -> tuple[str, ...]:
    with pytest.raises(ContractError) as exc:
        validate_spec(data, given)
    return exc.value.errors


def test_a_valid_spec_is_accepted_from_json() -> None:
    out = validate_spec(json.dumps(spec()), GIVEN)
    assert out.rules[0].id == "BR-CBACT04C-003"


def test_a_rule_without_a_citation_is_rejected_naming_the_rule() -> None:
    errors = errors_of(spec(rules=[rule(citations=[])]))
    assert any(e.startswith("rules[0] (BR-CBACT04C-003).citations") for e in errors)


def test_a_rule_may_cite_a_copybook_of_the_context() -> None:
    cite = [{"path": "CVTRA01Y.cpy", "start_line": 5, "end_line": 9}]
    out = validate_spec(spec(rules=[rule(citations=cite)]), GIVEN)
    assert cited_files(out, GIVEN) == {"CVTRA01Y.cpy": COPY}


def test_the_line_range_is_checked_against_the_cited_file() -> None:
    cite = [{"path": "CVTRA01Y.cpy", "start_line": 30, "end_line": 41}]
    errors = errors_of(spec(rules=[rule(citations=cite)]))
    assert errors == (
        "rules[0] (BR-CBACT04C-003).citations[0]: L30-L41 is outside CVTRA01Y.cpy "
        "(40 lines)",
    )


def test_a_file_outside_the_context_cannot_be_cited() -> None:
    cite = [{"path": "OTHER.cbl", "start_line": 1, "end_line": 2}]
    errors = errors_of(spec(rules=[rule(citations=cite)]))
    assert errors == (
        "rules[0] (BR-CBACT04C-003).citations[0].path: OTHER.cbl is not in the "
        "module's context",
    )


def test_a_spec_whose_source_changed_is_refused() -> None:
    stale = AnalystOutput.of(AnalystContent.model_validate(spec()), GIVEN)
    stale = stale.model_copy(update={"source_sha256": "c" * 64})
    assert check_spec(stale, GIVEN) == [
        "source_sha256: the module changed since the context was issued"
    ]


@pytest.mark.parametrize(
    "field", ["run_id", "module_path", "source_sha256", "contract"]
)
def test_the_agent_cannot_set_what_the_workflow_fills_in(field: str) -> None:
    errors = errors_of(spec(**{field: "x"}))
    assert any(e.startswith(f"{field}:") for e in errors), errors


def test_the_workflow_fills_in_the_run_module_and_hash() -> None:
    out = validate_spec(spec(), GIVEN)
    assert (out.run_id, out.module_path, out.source_sha256) == (7, "CBACT04C.cbl", MOD)


def test_the_module_part_of_a_rule_id_must_match_the_module() -> None:
    errors = errors_of(spec(rules=[rule(id="BR-CBACT02C-001")]))
    assert errors == (
        "rules[0] (BR-CBACT02C-001).id: the module part must be CBACT04C "
        "(BR-CBACT04C-NNN)",
    )


def test_module_keys() -> None:
    assert module_key("app/cbl/CBACT04C.cbl") == "CBACT04C"
    assert module_key("pkg/order_service.py") == "ORDER_SERVICE"
    assert module_key("w_main.srw") == "W_MAIN"


def test_errors_name_the_failing_field() -> None:
    bad = spec(purpose="", colour="red", rules=[rule(id="R1", confidence="sure")])
    errors = errors_of(bad)
    assert any(e.startswith("purpose:") for e in errors)
    assert any(e.startswith("colour:") for e in errors)  # unknown field
    assert any(e.startswith("rules[0] (R1).id:") for e in errors)
    assert any(e.startswith("rules[0] (R1).confidence:") for e in errors)


def test_a_reversed_line_range_is_refused() -> None:
    cite = [{"path": "CBACT04C.cbl", "start_line": 9, "end_line": 3}]
    errors = errors_of(spec(rules=[rule(citations=cite)]))
    assert any("end_line is before start_line" in e for e in errors)


def test_rule_ids_are_unique() -> None:
    errors = errors_of(spec(rules=[rule(), rule()]))
    assert any("BR-CBACT04C-003 used more than once" in e for e in errors)


def test_the_input_must_list_the_modules_own_file() -> None:
    with pytest.raises(ContractError, match="the module's own file is missing"):
        parse(
            AnalystInput,
            {
                "run_id": 1,
                "module_path": "A.cbl",
                "language": "cobol",
                "files": [{"path": "B.cpy", "sha256": COPY, "lines": 3}],
            },
        )


# --- Reviewer ----------------------------------------------------------------

SPEC = AnalystOutput.of(AnalystContent.model_validate(spec()), GIVEN)


def review_input(run_id: int = 9) -> ReviewerInput:
    return ReviewerInput(run_id=run_id, spec=SPEC, files=GIVEN.files)


def review(**over: Any) -> dict[str, Any]:
    r: dict[str, Any] = {"verdict": "accept"}
    r.update(over)
    return r


def test_an_accepting_review_is_valid() -> None:
    assert validate_review(review(), review_input()).verdict == "accept"


def test_a_rejection_needs_a_finding() -> None:
    with pytest.raises(ContractError, match="a rejection needs at least one finding"):
        validate_review(review(verdict="reject"), review_input())
    found = [{"rule_id": "BR-CBACT04C-003", "problem": "L415-L440 set no rate"}]
    out = validate_review(review(verdict="reject", findings=found), review_input())
    assert out.findings[0].rule_id == "BR-CBACT04C-003"


def test_a_finding_must_be_about_a_rule_of_the_spec() -> None:
    found = [{"rule_id": "BR-CBACT04C-999", "problem": "x"}]
    with pytest.raises(ContractError, match=r"findings\[0\].rule_id"):
        validate_review(review(verdict="reject", findings=found), review_input())


def test_a_run_may_not_review_its_own_spec() -> None:
    with pytest.raises(ValueError, match="may not review the spec it wrote"):
        review_input(run_id=7)
    with pytest.raises(ContractError, match="may not review the spec it wrote"):
        parse(ReviewerOutput, {**review(), "run_id": 7, "spec_run_id": 7})
    out = validate_review(review(), review_input())
    assert (out.run_id, out.spec_run_id) == (9, 7)


# --- costs -------------------------------------------------------------------


def test_unreported_usage_is_unknown_never_zero() -> None:
    cost = RunCost(stage="spec", agent="analyst", input_tokens=0)
    assert cost.shown() == {
        "input_tokens": "0",
        "output_tokens": "unknown",
        "cost_usd": "unknown",
    }
    assert RunCost(stage="s", agent="a", cost_usd=0.5).shown()["cost_usd"] == "0.5000"
