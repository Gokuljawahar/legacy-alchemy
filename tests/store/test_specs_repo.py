"""The spec repository (task 17): every write is idempotent by run id."""

from __future__ import annotations

from pathlib import Path

import pytest

from legacy_alchemy.store import Store, StoreError, open_store
from legacy_alchemy.store.models import CitationInput, RuleInput

H1, H2 = "1" * 64, "2" * 64
RULE = RuleInput(
    "BR-A-001",
    "Default rate",
    "DEFAULT applies.",
    "high",
    (CitationInput("A.cbl", 10, 12, H1), CitationInput("B.cpy", 3, 4, H2)),
)


@pytest.fixture
def store(tmp_path: Path) -> Store:
    s = open_store(tmp_path / "state.db", backup=False)
    p = s.projects.ensure("demo", str(tmp_path))
    for agent in ("analyst", "reviewer", "analyst", "reviewer"):
        s.runs.start(p.id, agent, f"{agent}-input@1", {})
    yield s  # type: ignore[misc]
    s.close()


def test_saving_the_same_run_again_does_not_add_an_attempt(store: Store) -> None:
    first = store.specs.save(1, "A.cbl", H1, 1, "analyst-output@1", {"x": 1}, [RULE])
    again = store.specs.save(1, "A.cbl", H1, 1, "analyst-output@1", {"x": 2}, [RULE])
    assert again == first and first.attempt == 1
    assert len(store.specs.for_module(1, "A.cbl")) == 1
    assert store.specs.citations(first.id) == list(RULE.citations)


def test_another_run_is_the_next_attempt_and_keeps_the_first(store: Store) -> None:
    first = store.specs.save(1, "A.cbl", H1, 1, "analyst-output@1", {}, [RULE])
    store.specs.save_review(first.id, 2, "reject", "reviewer-output@1", [{"p": 1}])
    store.specs.set_status(first.id, "rejected")
    second = store.specs.save(1, "A.cbl", H1, 3, "analyst-output@1", {}, [RULE])
    assert [(s.attempt, s.status) for s in store.specs.for_module(1, "A.cbl")] == [
        (1, "rejected"),
        (2, "draft"),
    ]
    assert [r.verdict for r in store.specs.reviews(first.id)] == ["reject"]
    assert second.attempt == 2


def test_a_review_is_saved_once_and_never_by_the_author(store: Store) -> None:
    spec = store.specs.save(1, "A.cbl", H1, 1, "analyst-output@1", {}, [])
    with pytest.raises(StoreError, match="may not review the spec it wrote"):
        store.specs.save_review(spec.id, 1, "accept", "reviewer-output@1", [])
    first = store.specs.save_review(spec.id, 2, "accept", "reviewer-output@1", [])
    assert (
        store.specs.save_review(spec.id, 2, "accept", "reviewer-output@1", []) == first
    )
    assert len(store.specs.reviews(spec.id)) == 1


def test_spec_keeps_the_relate_generation_of_its_agent_run(store: Store) -> None:
    run = store.runs.start(
        1,
        "analyst",
        "analyst-input@1",
        {},
        graph_generation=12,
    )
    spec = store.specs.save(1, "A.cbl", H1, run.id, "analyst-output@1", {}, [RULE])
    assert store.runs.get(run.id).graph_generation == 12  # type: ignore[union-attr]
    assert spec.graph_generation == 12


def test_unreported_usage_is_stored_as_null_once(store: Store) -> None:
    first = store.specs.add_cost(1, 1, "specs", "analyst", output_tokens=40)
    assert store.specs.add_cost(1, 1, "specs", "analyst", output_tokens=99) == first
    assert (first.input_tokens, first.output_tokens, first.cost_usd) == (None, 40, None)
