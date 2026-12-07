"""Phase 1 offline ingestion CLI: load all workbook sheets, clean, export CSV/JSONL, and build SQLite store."""

from __future__ import annotations

import argparse
import csv
import json
import os
import sqlite3
from collections import Counter
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from ingest.cleaners import (
    DATA_DICTIONARY_REQUIRED_COLUMNS,
    REQUIRED_SHEETS,
    SOURCES_REQUIRED_COLUMNS,
    TITLES_REQUIRED_COLUMNS,
    WHERE_TO_WATCH_REQUIRED_COLUMNS,
    IngestionValidationError,
    clean_csv_tags,
    clean_str,
    clean_title_row,
    clean_where_to_watch_row,
    validate_dataset_integrity,
    validate_headers,
)

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_WORKBOOK = BASE_DIR / "data" / "movie_buddy_starter_3000.xlsx"
DEFAULT_PROCESSED_DIR = BASE_DIR / "data" / "processed"
DEFAULT_ARTIFACTS_DIR = BASE_DIR / "artifacts"


def _iter_sheet_dicts(
    ws: Any,
    sheet_name: str,
    required_columns: tuple[str, ...],
) -> tuple[list[str], list[dict[str, Any]]]:
    """Read an openpyxl worksheet into a list of raw row dicts keyed by header."""
    rows_iter = ws.iter_rows(values_only=True)
    try:
        raw_headers = list(next(rows_iter))
    except StopIteration as exc:
        raise IngestionValidationError(f"Sheet '{sheet_name}' is empty") from exc

    header_map = validate_headers(sheet_name, raw_headers, required_columns)
    ordered_headers = [
        h for h, _ in sorted(header_map.items(), key=lambda kv: kv[1])
    ]

    records: list[dict[str, Any]] = []
    for row in rows_iter:
        if all(cell is None or str(cell).strip() == "" for cell in row):
            continue
        record = {
            col: row[idx] if idx < len(row) else None
            for col, idx in header_map.items()
        }
        records.append(record)
    return ordered_headers, records


def load_and_clean_workbook(workbook_path: Path) -> dict[str, Any]:
    """Load all 4 sheets from the Excel workbook and return cleaned datasets."""
    if not workbook_path.exists():
        raise FileNotFoundError(f"Workbook not found: {workbook_path}")

    wb = load_workbook(workbook_path, read_only=True, data_only=True)
    try:
        missing_sheets = [s for s in REQUIRED_SHEETS if s not in wb.sheetnames]
        if missing_sheets:
            raise IngestionValidationError(
                f"Workbook missing required sheets: {missing_sheets}"
            )

        _, raw_titles = _iter_sheet_dicts(
            wb["Titles"], "Titles", TITLES_REQUIRED_COLUMNS
        )
        _, raw_wtw = _iter_sheet_dicts(
            wb["Where to watch"], "Where to watch", WHERE_TO_WATCH_REQUIRED_COLUMNS
        )
        _, raw_dd = _iter_sheet_dicts(
            wb["Data dictionary"], "Data dictionary", DATA_DICTIONARY_REQUIRED_COLUMNS
        )
        _, raw_sources = _iter_sheet_dicts(
            wb["Sources and credits"], "Sources and credits", SOURCES_REQUIRED_COLUMNS
        )
    finally:
        wb.close()

    cleaned_titles = [clean_title_row(row) for row in raw_titles]
    cleaned_wtw = [clean_where_to_watch_row(row) for row in raw_wtw]
    validate_dataset_integrity(cleaned_titles, cleaned_wtw)

    cleaned_dd = [
        {
            "sheet": clean_str(row.get("sheet")),
            "column": clean_str(row.get("column")),
            "meaning": clean_str(row.get("meaning")),
            "source": clean_str(row.get("source")),
            "used_for": clean_str(row.get("used_for")),
        }
        for row in raw_dd
    ]
    cleaned_sources = [
        {
            "item": clean_str(row.get("item")),
            "credit": clean_str(row.get("credit")),
        }
        for row in raw_sources
    ]

    return {
        "titles": cleaned_titles,
        "where_to_watch": cleaned_wtw,
        "data_dictionary": cleaned_dd,
        "sources_and_credits": cleaned_sources,
    }


def _atomic_write_csv(
    path: Path, fieldnames: list[str], rows: list[dict[str, Any]]
) -> None:
    """Write rows to CSV atomically via a temporary file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    with tmp_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            serialized = {
                k: ("" if row[k] is None else row[k]) for k in fieldnames
            }
            writer.writerow(serialized)
    os.replace(tmp_path, path)


def _atomic_write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    """Write rows to JSONL atomically via a temporary file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    with tmp_path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    os.replace(tmp_path, path)


def write_processed_files(
    cleaned: dict[str, Any], processed_dir: Path
) -> dict[str, str]:
    """Save all cleaned sheets to data/processed as CSV and JSONL."""
    processed_dir.mkdir(parents=True, exist_ok=True)

    titles_cols = list(TITLES_REQUIRED_COLUMNS)
    wtw_cols = list(WHERE_TO_WATCH_REQUIRED_COLUMNS)
    dd_cols = list(DATA_DICTIONARY_REQUIRED_COLUMNS)
    sources_cols = list(SOURCES_REQUIRED_COLUMNS)

    files = {
        "titles_csv": processed_dir / "titles.csv",
        "titles_jsonl": processed_dir / "titles.jsonl",
        "where_to_watch_csv": processed_dir / "where_to_watch.csv",
        "where_to_watch_jsonl": processed_dir / "where_to_watch.jsonl",
        "data_dictionary_csv": processed_dir / "data_dictionary.csv",
        "sources_and_credits_csv": processed_dir / "sources_and_credits.csv",
    }

    _atomic_write_csv(files["titles_csv"], titles_cols, cleaned["titles"])
    _atomic_write_jsonl(files["titles_jsonl"], cleaned["titles"])
    _atomic_write_csv(
        files["where_to_watch_csv"], wtw_cols, cleaned["where_to_watch"]
    )
    _atomic_write_jsonl(files["where_to_watch_jsonl"], cleaned["where_to_watch"])
    _atomic_write_csv(
        files["data_dictionary_csv"], dd_cols, cleaned["data_dictionary"]
    )
    _atomic_write_csv(
        files["sources_and_credits_csv"],
        sources_cols,
        cleaned["sources_and_credits"],
    )

    return {k: str(v) for k, v in files.items()}


def write_sqlite_catalog(cleaned: dict[str, Any], db_path: Path) -> None:
    """Build SQLite catalog database atomically with indexes."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = db_path.with_suffix(".db.tmp")
    if tmp_path.exists():
        tmp_path.unlink()

    conn = sqlite3.connect(tmp_path)
    try:
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.executescript(
            """
            CREATE TABLE titles (
                title_id TEXT PRIMARY KEY,
                type TEXT NOT NULL,
                title TEXT NOT NULL,
                original_title TEXT,
                language TEXT NOT NULL,
                industry TEXT NOT NULL,
                origin_country TEXT,
                release_year INTEGER,
                era TEXT,
                runtime_min REAL,
                length_bucket TEXT,
                seasons INTEGER,
                episodes INTEGER,
                binge_hours REAL,
                status TEXT,
                certification_in TEXT NOT NULL,
                genres TEXT,
                keywords TEXT,
                mood TEXT,
                themes TEXT,
                intensity TEXT,
                watch_with TEXT,
                content_notes TEXT,
                hook TEXT,
                overview TEXT,
                director_or_creator TEXT,
                top_cast TEXT,
                rating REAL,
                vote_count INTEGER,
                popularity REAL,
                streaming_in TEXT,
                free_to_watch INTEGER NOT NULL,
                watch_page_url TEXT,
                poster_url TEXT,
                tmdb_url TEXT,
                imdb_url TEXT,
                has_plot INTEGER NOT NULL,
                search_text TEXT NOT NULL,
                data_as_of TEXT NOT NULL
            );

            CREATE TABLE where_to_watch (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title_id TEXT NOT NULL REFERENCES titles(title_id),
                title TEXT,
                platform TEXT NOT NULL,
                platform_group TEXT NOT NULL,
                access_type TEXT NOT NULL,
                region TEXT NOT NULL,
                as_of TEXT NOT NULL
            );

            CREATE TABLE data_dictionary (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sheet TEXT NOT NULL,
                column_name TEXT NOT NULL,
                meaning TEXT,
                source TEXT,
                used_for TEXT
            );

            CREATE TABLE sources_and_credits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                item TEXT NOT NULL,
                credit TEXT NOT NULL
            );
            """
        )

        titles_params = [
            (
                r["title_id"],
                r["type"],
                r["title"],
                r["original_title"],
                r["language"],
                r["industry"],
                r["origin_country"],
                r["release_year"],
                r["era"],
                r["runtime_min"],
                r["length_bucket"],
                r["seasons"],
                r["episodes"],
                r["binge_hours"],
                r["status"],
                r["certification_in"],
                r["genres"],
                r["keywords"],
                r["mood"],
                r["themes"],
                r["intensity"],
                r["watch_with"],
                r["content_notes"],
                r["hook"],
                r["overview"],
                r["director_or_creator"],
                r["top_cast"],
                r["rating"],
                r["vote_count"],
                r["popularity"],
                r["streaming_in"],
                1 if r["free_to_watch"] else 0,
                r["watch_page_url"],
                r["poster_url"],
                r["tmdb_url"],
                r["imdb_url"],
                1 if r["has_plot"] else 0,
                r["search_text"],
                r["data_as_of"],
            )
            for r in cleaned["titles"]
        ]
        conn.executemany(
            f"""
            INSERT INTO titles ({", ".join(TITLES_REQUIRED_COLUMNS)})
            VALUES ({", ".join(["?"] * len(TITLES_REQUIRED_COLUMNS))})
            """,
            titles_params,
        )

        wtw_params = [
            (
                r["title_id"],
                r["title"],
                r["platform"],
                r["platform_group"],
                r["access_type"],
                r["region"],
                r["as_of"],
            )
            for r in cleaned["where_to_watch"]
        ]
        conn.executemany(
            """
            INSERT INTO where_to_watch (
                title_id, title, platform, platform_group, access_type, region, as_of
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            wtw_params,
        )

        conn.executemany(
            """
            INSERT INTO data_dictionary (sheet, column_name, meaning, source, used_for)
            VALUES (?, ?, ?, ?, ?)
            """,
            [
                (r["sheet"], r["column"], r["meaning"], r["source"], r["used_for"])
                for r in cleaned["data_dictionary"]
            ],
        )

        conn.executemany(
            "INSERT INTO sources_and_credits (item, credit) VALUES (?, ?)",
            [(r["item"], r["credit"]) for r in cleaned["sources_and_credits"]],
        )

        conn.executescript(
            """
            CREATE INDEX idx_titles_type ON titles(type);
            CREATE INDEX idx_titles_language ON titles(language);
            CREATE INDEX idx_titles_industry ON titles(industry);
            CREATE INDEX idx_titles_release_year ON titles(release_year);
            CREATE INDEX idx_titles_runtime_min ON titles(runtime_min);
            CREATE INDEX idx_titles_free_to_watch ON titles(free_to_watch);
            CREATE INDEX idx_titles_certification_in ON titles(certification_in);
            CREATE INDEX idx_wtw_title_id ON where_to_watch(title_id);
            CREATE INDEX idx_wtw_platform_group ON where_to_watch(platform_group);
            CREATE INDEX idx_wtw_access_type ON where_to_watch(access_type);
            """
        )
        conn.commit()
    finally:
        conn.close()

    os.replace(tmp_path, db_path)


def build_manifest(cleaned: dict[str, Any]) -> dict[str, Any]:
    """Generate dataset manifest with counts and filter vocabularies."""
    titles = cleaned["titles"]
    wtw = cleaned["where_to_watch"]

    def _collect_tokens(field: str) -> list[str]:
        tokens: set[str] = set()
        for row in titles:
            for item in clean_csv_tags(row.get(field)):
                tokens.add(item)
        return sorted(tokens)

    snapshot_dates = sorted({r["data_as_of"] for r in titles} | {r["as_of"] for r in wtw})
    type_counts = Counter(r["type"] for r in titles)

    return {
        "snapshot_date": snapshot_dates[-1] if snapshot_dates else None,
        "snapshot_dates": snapshot_dates,
        "row_counts": {
            "titles": len(titles),
            "movies": type_counts.get("Movie", 0),
            "series": type_counts.get("Series", 0),
            "where_to_watch": len(wtw),
            "data_dictionary": len(cleaned["data_dictionary"]),
            "sources_and_credits": len(cleaned["sources_and_credits"]),
        },
        "vocabularies": {
            "languages": sorted({r["language"] for r in titles if r["language"]}),
            "industries": sorted({r["industry"] for r in titles if r["industry"]}),
            "eras": sorted({r["era"] for r in titles if r["era"]}),
            "length_buckets": sorted(
                {r["length_bucket"] for r in titles if r["length_bucket"]}
            ),
            "moods": _collect_tokens("mood"),
            "themes": _collect_tokens("themes"),
            "genres": _collect_tokens("genres"),
            "intensities": sorted({r["intensity"] for r in titles if r["intensity"]}),
            "watch_with": _collect_tokens("watch_with"),
            "content_notes": _collect_tokens("content_notes"),
            "certifications": sorted(
                {r["certification_in"] for r in titles if r["certification_in"]}
            ),
            "access_types": sorted({r["access_type"] for r in wtw}),
            "platform_groups": sorted({r["platform_group"] for r in wtw}),
        },
        "credits": cleaned["sources_and_credits"],
    }


def write_manifest(manifest: dict[str, Any], manifest_path: Path) -> None:
    """Write manifest JSON atomically."""
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = manifest_path.with_suffix(".json.tmp")
    tmp_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    os.replace(tmp_path, manifest_path)


def run_build(
    workbook_path: Path = DEFAULT_WORKBOOK,
    processed_dir: Path = DEFAULT_PROCESSED_DIR,
    artifacts_dir: Path = DEFAULT_ARTIFACTS_DIR,
) -> dict[str, Any]:
    """Run full Phase 1 load, clean, export, and SQLite build pipeline."""
    cleaned = load_and_clean_workbook(workbook_path)
    processed_files = write_processed_files(cleaned, processed_dir)
    write_sqlite_catalog(cleaned, artifacts_dir / "catalog.db")
    manifest = build_manifest(cleaned)
    write_manifest(manifest, artifacts_dir / "manifest.json")
    return {
        "row_counts": manifest["row_counts"],
        "snapshot_date": manifest["snapshot_date"],
        "processed_files": processed_files,
        "catalog_db": str(artifacts_dir / "catalog.db"),
        "manifest_json": str(artifacts_dir / "manifest.json"),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Movie Buddy Phase 1 ingestion")
    parser.add_argument("--workbook", type=Path, default=DEFAULT_WORKBOOK)
    parser.add_argument("--processed-dir", type=Path, default=DEFAULT_PROCESSED_DIR)
    parser.add_argument("--artifacts-dir", type=Path, default=DEFAULT_ARTIFACTS_DIR)
    args = parser.parse_args()

    summary = run_build(
        workbook_path=args.workbook,
        processed_dir=args.processed_dir,
        artifacts_dir=args.artifacts_dir,
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
