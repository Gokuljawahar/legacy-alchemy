"""Lens files: the checklists that replaced the 17 role agents (task 14).

Each role's concerns became checks and its recommendations stayed
recommendations. CHECKS_BEFORE was counted from the role code before it was
deleted (concerns raised; fixed plus conditional recommendations), so a lens
that loses a check fails here.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from legacy_alchemy.agents import lenses
from legacy_alchemy.agents.lenses import LensError, parse_lens

# role: (concerns, recommendations including conditional ones)
CHECKS_BEFORE = {
    "api_designer": (3, 5),
    "backend_engineer": (4, 5),
    "business_analyst": (4, 5),
    "cloud_engineer": (3, 6),
    "data_engineer": (4, 5),
    "database_admin": (4, 6),
    "devops_engineer": (4, 6),
    "documentation_writer": (3, 5),
    "frontend_engineer": (3, 5),
    "ml_engineer": (3, 5),
    "performance_engineer": (4, 6),
    "platform_engineer": (2, 5),
    "qa_engineer": (4, 6),
    "security_engineer": (5, 7),
    "solution_architect": (4, 5),
    "sre": (5, 6),
    "tech_lead": (5, 7),
}


def test_every_role_has_a_lens_with_the_same_id() -> None:
    assert sorted(lenses.load_lenses()) == sorted(CHECKS_BEFORE)


@pytest.mark.parametrize("role", sorted(CHECKS_BEFORE))
def test_every_check_of_the_role_is_in_its_lens(role: str) -> None:
    lens = lenses.load_lenses()[role]
    concerns, recommendations = CHECKS_BEFORE[role]
    assert len(lens.checks) == concerns
    assert len(lens.recommendations) == recommendations
    assert lens.keywords and lens.description and lens.facts


def test_listing_order_is_the_old_registry_order() -> None:
    assert list(lenses.load_lenses())[:3] == [
        "backend_engineer",
        "frontend_engineer",
        "qa_engineer",
    ]


GOOD = """+++
id = "x"
label = "X"
description = "d"
order = 1
keywords = ["k"]

[[facts]]
name = "f"
label = "F"
terms = ["a"]
+++
## Checks

- one

## Recommendations

- two
"""


def test_a_lens_file_is_read_with_its_checks() -> None:
    lens = parse_lens(GOOD)
    assert lens.checks == ("one",)
    assert lens.recommendations == ("two",)
    assert lens.facts[0].terms == ("a",)


@pytest.mark.parametrize(
    "broken",
    [
        GOOD.replace("+++\nid", "id", 1),  # no front matter
        GOOD.replace('terms = ["a"]', 'terms = ["a"]\npath = "b"'),  # two sources
        GOOD.replace('terms = ["a"]', 'path = "("'),  # a regex that does not compile
        GOOD.replace("order = 1", 'order = 1\ncolour = "red"'),  # unknown key
        GOOD.replace('terms = ["a"]', 'graph = "everything"'),  # unknown graph fact
    ],
)
def test_a_malformed_lens_is_rejected_when_loaded(broken: str) -> None:
    with pytest.raises(LensError):
        parse_lens(broken, "broken.md")


def test_a_lens_must_be_named_after_its_id(tmp_path: Path) -> None:
    (tmp_path / "other.md").write_text(GOOD, encoding="utf-8")
    with pytest.raises(LensError, match="differs from the file name"):
        lenses.load_lenses.__wrapped__(tmp_path)


def test_routing_always_includes_the_tech_lead() -> None:
    assert lenses.route("security tokens")[:2] == ["tech_lead", "security_engineer"]


def test_routing_falls_back_to_the_default_lenses() -> None:
    assert lenses.route("zzz") == [
        "tech_lead",
        "solution_architect",
        "backend_engineer",
    ]


def test_the_topic_drops_question_words() -> None:
    assert lenses.extract_topic("How do I modernise the payment module?") == (
        "payment module"
    )
