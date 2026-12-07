"""Phase 1 ingestion, cleaning, and data-integrity tests."""

from __future__ import annotations

import csv
import json
import sqlite3
from pathlib import Path

import pytest

from ingest.build import DEFAULT_ARTIFACTS_DIR, DEFAULT_PROCESSED_DIR, DEFAULT_WORKBOOK, run_build
from ingest.cleaners import (
    IngestionValidationError,
    clean_title_row,
    clean_where_to_watch_row,
    normalize_certification,
    validate_dataset_integrity,
)


def test_normalize_certification_rules() -> None:
    """Empty certifications become Unknown; whitespace and U/A normalize cleanly."""
    assert normalize_certification(None) == "Unknown"
    assert normalize_certification("") == "Unknown"
    assert normalize_certification("   ") == "Unknown"
    assert normalize_certification("UA ") == "UA"
    assert normalize_certification("U/A") == "UA"
    assert normalize_certification("U/A 16+") == "U/A 16+"


def test_validation_rejects_non_india_and_orphans() -> None:
    """Validation catches non-IN region and orphan/missing joins."""
    with pytest.raises(IngestionValidationError):
        clean_where_to_watch_row(
            {
                "title_id": "m_1",
                "title": "Test",
                "platform": "Hulu",
                "platform_group": "Hulu",
                "access_type": "Subscription",
                "region": "US",
                "as_of": "2026-11-21",
            }
        )

    valid_title = clean_title_row(
        {
            "title_id": "m_1",
            "type": "Movie",
            "title": "Test",
            "original_title": "Test",
            "language": "Hindi",
            "industry": "Bollywood",
            "origin_country": "IN",
            "release_year": 2024,
            "era": "2020s",
            "runtime_min": 110,
            "length_bucket": "1.5 to 2 hrs",
            "certification_in": None,
            "intensity": "Light",
            "watch_with": "Family",
            "hook": "Pitch",
            "overview": "Plot",
            "free_to_watch": 1,
            "has_plot": 1,
            "search_text": "Test movie search text",
            "data_as_of": "2026-11-21",
        }
    )
    assert valid_title["certification_in"] == "Unknown"

    with pytest.raises(IngestionValidationError):
        validate_dataset_integrity([valid_title], [])


def test_phase1_processed_files_and_catalog_db() -> None:
    """Verify Phase 1 outputs in data/processed and artifacts/catalog.db."""
    if not (DEFAULT_ARTIFACTS_DIR / "catalog.db").exists():
        run_build(DEFAULT_WORKBOOK, DEFAULT_PROCESSED_DIR, DEFAULT_ARTIFACTS_DIR)

    expected_processed = [
        "titles.csv",
        "titles.jsonl",
        "where_to_watch.csv",
        "where_to_watch.jsonl",
        "data_dictionary.csv",
        "sources_and_credits.csv",
    ]
    for name in expected_processed:
        assert (DEFAULT_PROCESSED_DIR / name).exists(), f"Missing {name}"

    with (DEFAULT_PROCESSED_DIR / "titles.csv").open(encoding="utf-8", newline="") as fh:
        titles_csv = list(csv.DictReader(fh))
    with (DEFAULT_PROCESSED_DIR / "where_to_watch.csv").open(
        encoding="utf-8", newline=""
    ) as fh:
        wtw_csv = list(csv.DictReader(fh))
    with (DEFAULT_PROCESSED_DIR / "data_dictionary.csv").open(
        encoding="utf-8", newline=""
    ) as fh:
        dd_csv = list(csv.DictReader(fh))
    with (DEFAULT_PROCESSED_DIR / "sources_and_credits.csv").open(
        encoding="utf-8", newline=""
    ) as fh:
        src_csv = list(csv.DictReader(fh))

    assert len(titles_csv) == 3000
    assert len(wtw_csv) == 8886
    assert len(dd_csv) == 46
    assert len(src_csv) == 5

    manifest = json.loads((DEFAULT_ARTIFACTS_DIR / "manifest.json").read_text("utf-8"))
    assert manifest["snapshot_date"] == "2026-11-21"
    assert manifest["row_counts"] == {
        "titles": 3000,
        "movies": 2477,
        "series": 523,
        "where_to_watch": 8886,
        "data_dictionary": 46,
        "sources_and_credits": 5,
    }

    conn = sqlite3.connect(DEFAULT_ARTIFACTS_DIR / "catalog.db")
    try:
        assert conn.execute("SELECT COUNT(*) FROM titles").fetchone()[0] == 3000
        assert (
            conn.execute("SELECT COUNT(*) FROM where_to_watch").fetchone()[0] == 8886
        )
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM titles WHERE certification_in = 'Unknown'"
            ).fetchone()[0]
            == 1226
        )
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM titles WHERE certification_in LIKE '% '"
            ).fetchone()[0]
            == 0
        )
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM titles WHERE runtime_min IS NULL"
            ).fetchone()[0]
            == 285
        )
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM titles WHERE runtime_min = 0"
            ).fetchone()[0]
            == 0
        )
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM where_to_watch WHERE region != 'IN'"
            ).fetchone()[0]
            == 0
        )
        orphans = conn.execute(
            """
            SELECT COUNT(*) FROM titles t
            LEFT JOIN where_to_watch w ON t.title_id = w.title_id
            WHERE w.title_id IS NULL
            """
        ).fetchone()[0]
        assert orphans == 0
    finally:
        conn.close()
