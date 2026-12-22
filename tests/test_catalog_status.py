"""Catalog statuses say what is really supported (platform-v1 task 12)."""

from __future__ import annotations

from legacy_alchemy import grammars


def test_a_language_without_a_query_is_not_validated() -> None:
    wrong = [
        lid
        for lid, spec in sorted(grammars.catalog().languages.items())
        if spec.status == "validated"
        and not (spec.query and (grammars.QUERIES_DIR / spec.query).is_file())
    ]
    assert wrong == []


def test_statuses_are_known() -> None:
    statuses = {s.status for s in grammars.catalog().languages.values()}
    assert statuses <= {"validated", "experimental"}
