"""Phase 2 chunking unit and dataset audit tests."""

from __future__ import annotations

import json

from ingest.chunker import (
    DEFAULT_CHUNK_MAP_JSON,
    DEFAULT_CHUNKS_JSONL,
    HARD_MODEL_LIMIT,
    build_enriched_chunk_text,
    build_header_prefix,
    chunk_text_with_limit,
    max_pool_by_title_id,
)


def _approx_token_count(text: str) -> int:
    """Deterministic offline token counter (~1.3 tokens/word + 2 special tokens)."""
    return int(len(text.split()) * 1.3) + 2


def test_enriched_chunk_includes_omitted_metadata() -> None:
    """Enriched chunk appends mood, themes, intensity, watch_with, director, cast."""
    row = {
        "title_id": "m_741926",
        "type": "Movie",
        "title": "Sugarless",
        "original_title": "Sugarless",
        "language": "Kannada",
        "industry": "Sandalwood",
        "release_year": 2022,
        "mood": "Hopeful",
        "themes": None,
        "intensity": "Medium",
        "watch_with": "Anyone",
        "director_or_creator": "Shashidhar KM",
        "top_cast": "Pruthvi Ambaar",
        "search_text": "Sugarless (2022). Kannada Film. Upcoming Kannada Film starring Pruthvi Ambaar",
    }
    enriched = build_enriched_chunk_text(row)
    assert "Industry: Sandalwood" in enriched
    assert "Mood: Hopeful" in enriched
    assert "Intensity: Medium" in enriched
    assert "Watch with: Anyone" in enriched
    assert "Director/Creator: Shashidhar KM" in enriched
    assert "Themes:" not in enriched  # Empty fields omitted cleanly
    assert "Cast:" not in enriched  # Pruthvi Ambaar already in search_text


def test_sentence_split_and_periodless_overflow_guard() -> None:
    """Synthetic >480-token inputs split safely below 512 tokens with header prefix."""
    prefix = build_header_prefix(
        {"title": "Long Saga", "release_year": 2025, "language": "Hindi", "type": "Movie"}
    )
    long_sentences = " ".join(
        f"Sentence number {i} explores friendship and college memories in Bengaluru."
        for i in range(60)
    )
    chunks = chunk_text_with_limit(
        title_id="m_999",
        header_prefix=prefix,
        text=long_sentences,
        count_tokens=_approx_token_count,
        max_tokens=150,
        overlap_tokens=20,
    )
    assert len(chunks) > 1
    assert all(c["chunk_id"].startswith("m_999#") for c in chunks)
    assert all(c["text"].startswith(prefix) for c in chunks)
    assert all(c["token_count"] <= 150 for c in chunks)

    # EC-CHK-03: periodless oversized text
    periodless = " ".join(f"word{i}" for i in range(250))
    word_chunks = chunk_text_with_limit(
        title_id="m_888",
        header_prefix=prefix,
        text=periodless,
        count_tokens=_approx_token_count,
        max_tokens=100,
        overlap_tokens=15,
    )
    assert len(word_chunks) > 1
    assert all(c["token_count"] <= 100 for c in word_chunks)


def test_max_pool_by_title_id_deduplicates() -> None:
    """EC-CHK-04: Multi-chunk scores max-pool cleanly to unique title_id."""
    pooled = max_pool_by_title_id(
        [("m_1#0", 0.62), ("m_1#1", 0.89), ("m_2#0", 0.75)]
    )
    assert pooled == {"m_1": 0.89, "m_2": 0.75}


def test_phase2_processed_chunks_artifact() -> None:
    """Verify data/processed/chunks.jsonl and artifacts/chunk_map.json exist and pass limits."""
    assert DEFAULT_CHUNKS_JSONL.exists(), "Run python -m ingest.chunker first"
    assert DEFAULT_CHUNK_MAP_JSON.exists(), "Run python -m ingest.chunker first"

    chunks = [
        json.loads(line)
        for line in DEFAULT_CHUNKS_JSONL.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    chunk_map = json.loads(DEFAULT_CHUNK_MAP_JSON.read_text(encoding="utf-8"))

    assert len(chunks) == 3000
    assert len(chunk_map) == 3000
    assert all(c["token_count"] <= HARD_MODEL_LIMIT for c in chunks)
    assert len({c["title_id"] for c in chunks}) == 3000
