"""Language statuses say what is really supported."""

from __future__ import annotations

from legacy_alchemy.languages import find_languages


def test_a_language_without_a_query_is_not_validated() -> None:
    wrong = [
        lang.id
        for lang in find_languages().languages.values()
        if lang.status == "validated" and not lang.query
    ]
    assert wrong == []


def test_statuses_are_known() -> None:
    statuses = {s.status for s in find_languages().languages.values()}
    assert statuses <= {"validated", "beta", "experimental"}


def test_cobol_and_powerbuilder_are_beta_until_accuracy_is_hand_checked() -> None:
    """docs/LARGE_CODEBASES.md: nobody has checked their accuracy on real code."""
    langs = find_languages().languages
    assert (langs["cobol"].status, langs["powerbuilder"].status) == ("beta", "beta")
