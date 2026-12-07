"""SQLite hard-filter gate, card hydration, and FR9 relaxation analyzer."""

from __future__ import annotations

import sqlite3
from dataclasses import replace
from pathlib import Path
from typing import Any

from app.parser import ParsedQuery

SEVERE_CONTENT_NOTES = (
    "Adults only (A)",
    "Gore",
    "Sexual content",
    "Suicide or self harm",
)


def _build_where_clause(parsed: ParsedQuery) -> tuple[str, list[Any]]:
    """Build deterministic SQLite WHERE clause and parameters for candidate filtering."""
    clauses: list[str] = ["t.has_plot = 1"]
    params: list[Any] = []

    if parsed.languages:
        placeholders = ", ".join(["?"] * len(parsed.languages))
        clauses.append(f"t.language IN ({placeholders})")
        params.extend(parsed.languages)

    if parsed.title_type:
        clauses.append("t.type = ?")
        params.append(parsed.title_type)

    if parsed.max_runtime_min is not None:
        # EC-FLT-01: Never treat NULL runtime_min as satisfying a strict cap
        clauses.append("t.runtime_min IS NOT NULL AND t.runtime_min <= ?")
        params.append(parsed.max_runtime_min)

    if parsed.max_seasons is not None:
        clauses.append("(t.seasons IS NOT NULL AND t.seasons <= ?)")
        params.append(parsed.max_seasons)

    if parsed.max_episodes is not None:
        clauses.append("(t.episodes IS NOT NULL AND t.episodes <= ?)")
        params.append(parsed.max_episodes)

    if parsed.era:
        clauses.append("t.era = ?")
        params.append(parsed.era)

    if parsed.min_year is not None:
        clauses.append("t.release_year >= ?")
        params.append(parsed.min_year)

    if parsed.max_year is not None:
        clauses.append("t.release_year <= ?")
        params.append(parsed.max_year)

    if parsed.min_rating is not None:
        clauses.append("t.rating IS NOT NULL AND t.rating >= ?")
        params.append(parsed.min_rating)

    for excl_genre in parsed.excluded_genres:
        clauses.append("(t.genres IS NULL OR LOWER(t.genres) NOT LIKE ?)")
        params.append(f"%{excl_genre.lower()}%")

    for excl_note in parsed.excluded_content_notes:
        clauses.append("(t.content_notes IS NULL OR LOWER(t.content_notes) NOT LIKE ?)")
        params.append(f"%{excl_note.lower()}%")

    # Guardrails: EC-GRD-03, EC-GRD-04, EC-GRD-05
    if parsed.safety_mode == "strict_kids":
        clauses.append("t.certification_in IN ('U', 'U/A 7+')")
        for note in SEVERE_CONTENT_NOTES + ("Violence", "Drugs"):
            clauses.append("(t.content_notes IS NULL OR LOWER(t.content_notes) NOT LIKE ?)")
            params.append(f"%{note.lower()}%")
    elif parsed.safety_mode == "family_safe":
        clauses.append("t.certification_in != 'A'")
        for note in SEVERE_CONTENT_NOTES:
            clauses.append("(t.content_notes IS NULL OR LOWER(t.content_notes) NOT LIKE ?)")
            params.append(f"%{note.lower()}%")

    # India-only Where to watch EXISTS subquery (prevents 1:N join fan-out)
    wtw_sub: list[str] = ["w.title_id = t.title_id", "w.region = 'IN'"]
    if parsed.access_types:
        ph = ", ".join(["?"] * len(parsed.access_types))
        wtw_sub.append(f"w.access_type IN ({ph})")
        params.extend(parsed.access_types)
    if parsed.platforms:
        ph = ", ".join(["?"] * len(parsed.platforms))
        wtw_sub.append(f"w.platform_group IN ({ph})")
        params.extend(parsed.platforms)
    if parsed.excluded_platforms:
        ph = ", ".join(["?"] * len(parsed.excluded_platforms))
        wtw_sub.append(f"w.platform_group NOT IN ({ph})")
        params.extend(parsed.excluded_platforms)

    clauses.append(f"EXISTS (SELECT 1 FROM where_to_watch w WHERE {' AND '.join(wtw_sub)})")
    return " AND ".join(clauses), params


def filter_candidates(db_path: Path, parsed: ParsedQuery) -> list[dict[str, Any]]:
    """Return all distinct title rows satisfying hard constraints in SQLite."""
    where_sql, params = _build_where_clause(parsed)
    sql = f"""
        SELECT
            t.title_id, t.type, t.title, t.original_title, t.language, t.industry,
            t.release_year, t.era, t.runtime_min, t.length_bucket,
            t.seasons, t.episodes, t.binge_hours, t.certification_in,
            t.genres, t.mood, t.themes, t.intensity, t.watch_with, t.content_notes,
            t.hook, t.director_or_creator, t.top_cast,
            t.rating, t.vote_count, t.popularity, t.free_to_watch,
            t.watch_page_url, t.poster_url, t.tmdb_url, t.imdb_url, t.data_as_of
        FROM titles t
        WHERE {where_sql}
    """
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def count_candidates(db_path: Path, parsed: ParsedQuery) -> int:
    """Count matching titles for counterfactual relaxation checks."""
    where_sql, params = _build_where_clause(parsed)
    conn = sqlite3.connect(db_path)
    try:
        return int(
            conn.execute(
                f"SELECT COUNT(*) FROM titles t WHERE {where_sql}", params
            ).fetchone()[0]
        )
    finally:
        conn.close()


def suggest_relaxations(db_path: Path, parsed: ParsedQuery) -> list[dict[str, Any]]:
    """FR9: Test dropping one constraint at a time and return verified options (>0)."""
    candidates: list[tuple[str, str, ParsedQuery]] = []

    if parsed.access_types:
        candidates.append(
            (
                "allow_paid",
                "Allow Subscription, Rent, or Buy options instead of Free only",
                replace(parsed, access_types=[]),
            )
        )
    if parsed.platforms:
        candidates.append(
            (
                "any_platform",
                f"Search across all India platforms (not only {', '.join(parsed.platforms)})",
                replace(parsed, platforms=[]),
            )
        )
    if parsed.max_runtime_min is not None:
        bumped = parsed.max_runtime_min + 30.0
        candidates.append(
            (
                "raise_runtime",
                f"Increase runtime limit from {int(parsed.max_runtime_min)} to {int(bumped)} min",
                replace(parsed, max_runtime_min=bumped),
            )
        )
    if parsed.languages:
        candidates.append(
            (
                "any_language",
                f"Include other languages beyond {', '.join(parsed.languages)}",
                replace(parsed, languages=[]),
            )
        )
    if parsed.title_type:
        other = "Series" if parsed.title_type == "Movie" else "Movies"
        candidates.append(
            (
                "any_format",
                f"Include both Movies and Series (not only {parsed.title_type})",
                replace(parsed, title_type=None),
            )
        )
    if parsed.safety_mode != "standard":
        candidates.append(
            (
                "relax_safety",
                "Include titles with Unknown India certification",
                replace(parsed, safety_mode="standard"),
            )
        )

    suggestions: list[dict[str, Any]] = []
    for key, label, relaxed_query in candidates:
        cnt = count_candidates(db_path, relaxed_query)
        if cnt > 0:
            suggestions.append({"key": key, "label": label, "matching_count": cnt})
    return suggestions


def fetch_watch_options(
    db_path: Path,
    title_ids: list[str],
    preferred_access: list[str] | None = None,
) -> dict[str, list[dict[str, str]]]:
    """Fetch all legal India Where to watch rows for the given title_ids."""
    if not title_ids:
        return {}
    placeholders = ", ".join(["?"] * len(title_ids))
    sql = f"""
        SELECT title_id, platform, platform_group, access_type, region, as_of
        FROM where_to_watch
        WHERE region = 'IN' AND title_id IN ({placeholders})
    """
    priority_order = {
        "Free": 0,
        "Free with ads": 1,
        "Subscription": 2,
        "Rent": 3,
        "Buy": 4,
    }
    pref_set = set(preferred_access or [])

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(sql, title_ids).fetchall()
    finally:
        conn.close()

    grouped: dict[str, list[dict[str, str]]] = {tid: [] for tid in title_ids}
    seen_pairs: set[tuple[str, str, str]] = set()
    for row in rows:
        tid = row["title_id"]
        pair = (tid, row["platform"], row["access_type"])
        if pair in seen_pairs:
            continue
        seen_pairs.add(pair)
        grouped[tid].append(
            {
                "platform": row["platform"],
                "platform_group": row["platform_group"],
                "access_type": row["access_type"],
                "region": row["region"],
                "as_of": row["as_of"],
            }
        )

    for tid, items in grouped.items():
        items.sort(
            key=lambda x: (
                0 if x["access_type"] in pref_set else 1,
                priority_order.get(x["access_type"], 9),
                x["platform"],
            )
        )
    return grouped
