"""Data cleaning, normalization, and validation helpers for Phase 1 ingestion."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

REQUIRED_SHEETS = (
    "Titles",
    "Where to watch",
    "Data dictionary",
    "Sources and credits",
)

TITLES_REQUIRED_COLUMNS = (
    "title_id",
    "type",
    "title",
    "original_title",
    "language",
    "industry",
    "origin_country",
    "release_year",
    "era",
    "runtime_min",
    "length_bucket",
    "seasons",
    "episodes",
    "binge_hours",
    "status",
    "certification_in",
    "genres",
    "keywords",
    "mood",
    "themes",
    "intensity",
    "watch_with",
    "content_notes",
    "hook",
    "overview",
    "director_or_creator",
    "top_cast",
    "rating",
    "vote_count",
    "popularity",
    "streaming_in",
    "free_to_watch",
    "watch_page_url",
    "poster_url",
    "tmdb_url",
    "imdb_url",
    "has_plot",
    "search_text",
    "data_as_of",
)

WHERE_TO_WATCH_REQUIRED_COLUMNS = (
    "title_id",
    "title",
    "platform",
    "platform_group",
    "access_type",
    "region",
    "as_of",
)

DATA_DICTIONARY_REQUIRED_COLUMNS = (
    "sheet",
    "column",
    "meaning",
    "source",
    "used_for",
)

SOURCES_REQUIRED_COLUMNS = ("item", "credit")


class IngestionValidationError(ValueError):
    """Raised when workbook schema or data integrity checks fail."""


def clean_str(value: Any) -> str | None:
    """Return a stripped string, or None when empty."""
    if value is None:
        return None
    text = str(value).strip()
    return text if text else None


def clean_int(value: Any) -> int | None:
    """Parse integer values safely while preserving missing values as None."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(round(value))
    text = str(value).strip()
    if not text:
        return None
    return int(round(float(text)))


def clean_float(value: Any) -> float | None:
    """Parse float values safely while preserving missing values as None."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text:
        return None
    return float(text)


def clean_bool(value: Any) -> bool:
    """Parse Excel boolean / 0-1 representations into Python bool."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(int(value))
    text = (str(value) if value is not None else "").strip().lower()
    if text in {"1", "true", "yes"}:
        return True
    if text in {"0", "false", "no", ""}:
        return False
    raise IngestionValidationError(f"Invalid boolean value: {value!r}")


def clean_iso_date(value: Any, field_name: str) -> str:
    """Normalize date/datetime/string cells to YYYY-MM-DD."""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = clean_str(value)
    if not text:
        raise IngestionValidationError(f"Missing required date in {field_name}")
    try:
        return date.fromisoformat(text[:10]).isoformat()
    except ValueError as exc:
        raise IngestionValidationError(
            f"Invalid ISO date {value!r} in {field_name}"
        ) from exc


def clean_csv_tags(value: Any) -> list[str]:
    """Split comma-separated tags, trim whitespace, and deduplicate preserving order."""
    text = clean_str(value)
    if not text:
        return []
    seen: set[str] = set()
    items: list[str] = []
    for part in text.split(","):
        token = part.strip()
        if token and token.lower() not in seen:
            seen.add(token.lower())
            items.append(token)
    return items


def normalize_certification(value: Any) -> str:
    """Normalize India certification; treat empty strictly as Unknown (never safe/unsafe)."""
    text = clean_str(value)
    if not text:
        return "Unknown"
    if text.upper() == "U/A":
        return "UA"
    return text


def validate_headers(
    sheet_name: str,
    actual_headers: list[str | None],
    required_columns: tuple[str, ...],
) -> dict[str, int]:
    """Validate required columns exist and return {column_name: index}."""
    header_map: dict[str, int] = {}
    for idx, col in enumerate(actual_headers):
        name = clean_str(col)
        if name and name not in header_map:
            header_map[name] = idx

    missing = [col for col in required_columns if col not in header_map]
    if missing:
        raise IngestionValidationError(
            f"Sheet '{sheet_name}' is missing required columns: {missing}"
        )
    return header_map


def clean_title_row(raw: dict[str, Any]) -> dict[str, Any]:
    """Clean and normalize a single row from the Titles sheet."""
    title_id = clean_str(raw.get("title_id"))
    if not title_id or not (title_id.startswith("m_") or title_id.startswith("tv_")):
        raise IngestionValidationError(f"Invalid title_id: {title_id!r}")

    title_type = clean_str(raw.get("type"))
    if title_type not in {"Movie", "Series"}:
        raise IngestionValidationError(f"Invalid type {title_type!r} for {title_id}")

    has_plot = clean_bool(raw.get("has_plot"))
    if not has_plot:
        raise IngestionValidationError(f"Title {title_id} has has_plot=False")

    search_text = clean_str(raw.get("search_text"))
    if not search_text:
        raise IngestionValidationError(f"Title {title_id} has empty search_text")

    genres_list = clean_csv_tags(raw.get("genres"))
    keywords_list = clean_csv_tags(raw.get("keywords"))
    mood_list = clean_csv_tags(raw.get("mood"))
    themes_list = clean_csv_tags(raw.get("themes"))
    watch_with_list = clean_csv_tags(raw.get("watch_with"))
    content_notes_list = clean_csv_tags(raw.get("content_notes"))
    streaming_in_list = clean_csv_tags(raw.get("streaming_in"))

    return {
        "title_id": title_id,
        "type": title_type,
        "title": clean_str(raw.get("title")),
        "original_title": clean_str(raw.get("original_title")),
        "language": clean_str(raw.get("language")),
        "industry": clean_str(raw.get("industry")),
        "origin_country": clean_str(raw.get("origin_country")),
        "release_year": clean_int(raw.get("release_year")),
        "era": clean_str(raw.get("era")),
        "runtime_min": clean_float(raw.get("runtime_min")),
        "length_bucket": clean_str(raw.get("length_bucket")),
        "seasons": clean_int(raw.get("seasons")),
        "episodes": clean_int(raw.get("episodes")),
        "binge_hours": clean_float(raw.get("binge_hours")),
        "status": clean_str(raw.get("status")),
        "certification_in": normalize_certification(raw.get("certification_in")),
        "genres": ", ".join(genres_list) if genres_list else None,
        "keywords": ", ".join(keywords_list) if keywords_list else None,
        "mood": ", ".join(mood_list) if mood_list else None,
        "themes": ", ".join(themes_list) if themes_list else None,
        "intensity": clean_str(raw.get("intensity")),
        "watch_with": ", ".join(watch_with_list) if watch_with_list else None,
        "content_notes": ", ".join(content_notes_list) if content_notes_list else None,
        "hook": clean_str(raw.get("hook")),
        "overview": clean_str(raw.get("overview")),
        "director_or_creator": clean_str(raw.get("director_or_creator")),
        "top_cast": clean_str(raw.get("top_cast")),
        "rating": clean_float(raw.get("rating")),
        "vote_count": clean_int(raw.get("vote_count")),
        "popularity": clean_float(raw.get("popularity")),
        "streaming_in": ", ".join(streaming_in_list) if streaming_in_list else None,
        "free_to_watch": clean_bool(raw.get("free_to_watch")),
        "watch_page_url": clean_str(raw.get("watch_page_url")),
        "poster_url": clean_str(raw.get("poster_url")),
        "tmdb_url": clean_str(raw.get("tmdb_url")),
        "imdb_url": clean_str(raw.get("imdb_url")),
        "has_plot": has_plot,
        "search_text": search_text,
        "data_as_of": clean_iso_date(raw.get("data_as_of"), "Titles.data_as_of"),
    }


def clean_where_to_watch_row(raw: dict[str, Any]) -> dict[str, Any]:
    """Clean and normalize a single row from the Where to watch sheet."""
    title_id = clean_str(raw.get("title_id"))
    if not title_id:
        raise IngestionValidationError("Where to watch row missing title_id")

    region = clean_str(raw.get("region"))
    if region != "IN":
        raise IngestionValidationError(
            f"Non-India region {region!r} in Where to watch for {title_id}"
        )

    access_type = clean_str(raw.get("access_type"))
    if access_type not in {"Subscription", "Free", "Free with ads", "Rent", "Buy"}:
        raise IngestionValidationError(
            f"Unexpected access_type {access_type!r} for {title_id}"
        )

    platform = clean_str(raw.get("platform"))
    platform_group = clean_str(raw.get("platform_group"))
    if not platform or not platform_group:
        raise IngestionValidationError(
            f"Missing platform/platform_group for {title_id}"
        )

    return {
        "title_id": title_id,
        "title": clean_str(raw.get("title")),
        "platform": platform,
        "platform_group": platform_group,
        "access_type": access_type,
        "region": region,
        "as_of": clean_iso_date(raw.get("as_of"), "Where to watch.as_of"),
    }


def validate_dataset_integrity(
    titles: list[dict[str, Any]],
    where_to_watch: list[dict[str, Any]],
) -> None:
    """Enforce cross-sheet referential and consistency invariants."""
    title_ids = [row["title_id"] for row in titles]
    unique_title_ids = set(title_ids)
    if len(title_ids) != len(unique_title_ids):
        raise IngestionValidationError("Duplicate title_id detected in Titles")

    wtw_title_ids = {row["title_id"] for row in where_to_watch}
    missing_wtw = unique_title_ids - wtw_title_ids
    if missing_wtw:
        raise IngestionValidationError(
            f"{len(missing_wtw)} Titles rows have no Where to watch entries"
        )

    orphan_wtw = wtw_title_ids - unique_title_ids
    if orphan_wtw:
        raise IngestionValidationError(
            f"{len(orphan_wtw)} Where to watch rows reference unknown title_id"
        )

    free_ids_from_wtw = {
        row["title_id"]
        for row in where_to_watch
        if row["access_type"] in {"Free", "Free with ads"}
    }
    free_ids_from_titles = {row["title_id"] for row in titles if row["free_to_watch"]}
    if free_ids_from_titles != free_ids_from_wtw:
        raise IngestionValidationError(
            "free_to_watch mismatch between Titles and Where to watch: "
            f"{len(free_ids_from_titles ^ free_ids_from_wtw)} diffs"
        )
