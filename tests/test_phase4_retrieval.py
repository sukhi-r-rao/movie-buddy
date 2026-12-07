"""Phase 4 tests for query parsing, SQLite hard filters, ChromaDB hybrid scoring, and FR9 relaxations."""

from __future__ import annotations

import pytest

from app.parser import parse_query
from app.retriever import MovieBuddyRetriever


@pytest.fixture(scope="module")
def retriever() -> MovieBuddyRetriever:
    """Shared retriever instance for Phase 4 tests."""
    return MovieBuddyRetriever(local_files_only=True)


def test_parse_multilingual_and_negations() -> None:
    """Parser extracts OR languages, industry aliases, length, free access, and negations."""
    p = parse_query(
        "Something light about friendship, Kannada or Hindi, under 2 hours, free to watch, no horror"
    )
    assert p.languages == ["Kannada", "Hindi"]
    assert p.max_runtime_min == 120.0
    assert p.access_types == ["Free", "Free with ads"]
    assert p.intensity == "Light"
    assert "Friendship" in p.themes
    assert "Horror" in p.excluded_genres


def test_reference_query_hard_constraints(retriever: MovieBuddyRetriever) -> None:
    """Reference query enforces Kannada/Hindi, <=120 min, and Free/Free with ads in India."""
    res = retriever.retrieve(
        "Something light about friendship, Kannada or Hindi, under 2 hours, free to watch"
    )
    assert 1 <= len(res["results"]) <= 5
    for card in res["results"]:
        assert card["language"] in {"Kannada", "Hindi"}
        assert card["runtime_min"] is not None and card["runtime_min"] <= 120.0
        assert any(
            w["access_type"] in {"Free", "Free with ads"} and w["region"] == "IN"
            for w in card["where_to_watch"]
        )
        assert card["as_of"] == "2026-11-21"


def test_korean_thriller_series_on_netflix(retriever: MovieBuddyRetriever) -> None:
    """K-drama/Korean thriller query returns Korean Series available on Netflix India."""
    res = retriever.retrieve("dark Korean thriller series on Netflix")
    assert 1 <= len(res["results"]) <= 5
    for card in res["results"]:
        assert card["language"] == "Korean"
        assert card["type"] == "Series"
        assert any(
            w["platform_group"] == "Netflix" and w["region"] == "IN"
            for w in card["where_to_watch"]
        )


def test_impossible_query_triggers_relaxations(retriever: MovieBuddyRetriever) -> None:
    """Zero-match query returns 0 fabricated titles and verified FR9 relaxations."""
    res = retriever.retrieve("French series under 1 hour free on aha")
    assert res["results"] == []
    assert res["candidate_count"] == 0
    assert len(res["relaxations"]) >= 1
    assert all(r["matching_count"] > 0 for r in res["relaxations"])
