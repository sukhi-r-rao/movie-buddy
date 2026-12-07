"""Phase 4 hybrid retrieval engine (SQLite hard filters + ChromaDB BGE-small)."""

from __future__ import annotations

import json
import math
import time
from pathlib import Path
from typing import Any

from app.catalog import fetch_watch_options, filter_candidates, suggest_relaxations
from app.embeddings import (
    COLLECTION_NAME,
    encode_query,
    get_chroma_collection,
    load_embedding_model,
    query_chroma,
)
from app.parser import ParsedQuery, parse_query

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = BASE_DIR / "artifacts" / "catalog.db"
DEFAULT_MANIFEST_PATH = BASE_DIR / "artifacts" / "manifest.json"
DEFAULT_CHROMA_DIR = BASE_DIR / "data" / "chroma"

MIN_SEMANTIC_FLOOR = 0.25


def _split_tags(value: str | None) -> set[str]:
    if not value:
        return set()
    return {part.strip().lower() for part in value.split(",") if part.strip()}


def _compute_metadata_boost(row: dict[str, Any], parsed: ParsedQuery) -> float:
    """Compute bounded metadata alignment boost (max 0.20)."""
    boost = 0.0
    row_moods = _split_tags(row.get("mood"))
    row_themes = _split_tags(row.get("themes"))
    row_genres = _split_tags(row.get("genres"))
    row_watch_with = _split_tags(row.get("watch_with"))

    if parsed.moods:
        hits = sum(1 for m in parsed.moods if m.lower() in row_moods)
        boost += min(0.08, 0.04 * hits)
    if parsed.themes:
        hits = sum(1 for t in parsed.themes if t.lower() in row_themes)
        boost += min(0.08, 0.05 * hits)
    if parsed.genres:
        hits = sum(1 for g in parsed.genres if g.lower() in row_genres)
        boost += min(0.04, 0.02 * hits)
    if parsed.intensity and (row.get("intensity") or "").lower() == parsed.intensity.lower():
        boost += 0.03
    if parsed.watch_with and parsed.watch_with.lower() in row_watch_with:
        boost += 0.02

    return round(min(0.20, boost), 4)


def _compute_quality_tiebreaker(row: dict[str, Any], parsed: ParsedQuery) -> float:
    """Compute bounded quality & popularity tie-breaker (max 0.08)."""
    rating = row.get("rating")
    vote_count = row.get("vote_count") or 0
    popularity = row.get("popularity") or 0.0

    rating_norm = (float(rating) / 10.0) if rating is not None else 0.0
    vote_norm = min(1.0, math.log1p(max(0, vote_count)) / 10.0)

    if parsed.popularity_bias == "hidden_gem":
        # Reward high rating + moderate votes + lower mainstream popularity
        pop_penalty = min(1.0, float(popularity) / 100.0)
        score = 0.05 * rating_norm + 0.03 * (1.0 - pop_penalty)
    elif parsed.popularity_bias == "popular":
        pop_norm = min(1.0, math.log1p(max(0.0, float(popularity))) / 8.0)
        score = 0.03 * rating_norm + 0.03 * vote_norm + 0.02 * pop_norm
    else:
        score = 0.05 * rating_norm + 0.03 * vote_norm

    return round(min(0.08, max(0.0, score)), 4)


def _build_grounded_reason(
    row: dict[str, Any],
    watch_options: list[dict[str, str]],
    parsed: ParsedQuery,
) -> str:
    """Deterministic grounded explanation referencing matched constraints & stored facts."""
    parts: list[str] = []
    if row.get("mood"):
        parts.append(f"{row['mood']} vibe")
    if row.get("themes"):
        parts.append(f"themes of {row['themes']}")
    elif row.get("genres"):
        parts.append(f"{row['genres']}")

    details: list[str] = [row["language"]]
    if row["type"] == "Movie" and row.get("runtime_min") is not None:
        details.append(f"{int(round(row['runtime_min']))} min")
    elif row["type"] == "Series" and row.get("seasons") is not None:
        details.append(f"{row['seasons']} season(s)")

    if parsed.access_types:
        matching_opts = [
            f"{w['platform']} ({w['access_type']})"
            for w in watch_options
            if w["access_type"] in parsed.access_types
        ]
        if matching_opts:
            details.append(f"available via {matching_opts[0]}")

    lead = ", ".join(parts) if parts else row["type"]
    return f"{lead} — {', '.join(details)}."


class MovieBuddyRetriever:
    """Stateful retrieval service combining SQLite hard filters with ChromaDB."""

    def __init__(
        self,
        db_path: Path = DEFAULT_DB_PATH,
        chroma_dir: Path = DEFAULT_CHROMA_DIR,
        manifest_path: Path = DEFAULT_MANIFEST_PATH,
        local_files_only: bool = True,
    ) -> None:
        self.db_path = db_path
        self.chroma_dir = chroma_dir
        self.manifest = (
            json.loads(manifest_path.read_text(encoding="utf-8"))
            if manifest_path.exists()
            else {}
        )
        self.vocabularies: dict[str, list[str]] = self.manifest.get("vocabularies", {})
        self.model = load_embedding_model(local_files_only=local_files_only)
        self.collection = get_chroma_collection(chroma_dir, COLLECTION_NAME)

    def retrieve(self, raw_query: str, top_k: int = 5) -> dict[str, Any]:
        """Run full Phase 4 retrieval pipeline and return up to 5 grounded titles."""
        t0 = time.perf_counter()
        parsed = parse_query(raw_query, vocabularies=self.vocabularies)
        candidates = filter_candidates(self.db_path, parsed)

        if not candidates:
            relaxations = suggest_relaxations(self.db_path, parsed)
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return {
                "query": raw_query,
                "parsed": parsed,
                "candidate_count": 0,
                "results": [],
                "relaxations": relaxations,
                "latency_ms": elapsed_ms,
            }

        semantic_by_id: dict[str, float] = {}
        if parsed.vibe_query:
            query_vec = encode_query(parsed.vibe_query, self.model)
            candidate_ids = [c["title_id"] for c in candidates]
            where_filter = (
                {"title_id": {"$in": candidate_ids}}
                if len(candidate_ids) < 3000
                else None
            )
            n_results = min(max(len(candidate_ids), 25), 3000)
            chroma_res = query_chroma(
                self.collection,
                query_vec,
                n_results=n_results,
                where=where_filter,
            )
            for cid, dist in zip(
                chroma_res["ids"][0], chroma_res["distances"][0]
            ):
                tid = cid.split("#", 1)[0]
                sim = max(0.0, 1.0 - float(dist))
                if tid not in semantic_by_id or sim > semantic_by_id[tid]:
                    semantic_by_id[tid] = sim

        scored: list[dict[str, Any]] = []
        for row in candidates:
            tid = row["title_id"]
            sem = round(semantic_by_id.get(tid, 0.0), 4)
            if parsed.vibe_query and sem < MIN_SEMANTIC_FLOOR:
                continue
            meta_boost = _compute_metadata_boost(row, parsed)
            qual = _compute_quality_tiebreaker(row, parsed)
            total = round(sem + meta_boost + qual, 4)
            scored.append(
                {
                    "row": row,
                    "scores": {
                        "semantic": sem,
                        "metadata_boost": meta_boost,
                        "quality_tiebreaker": qual,
                        "final": total,
                    },
                }
            )

        scored.sort(key=lambda item: item["scores"]["final"], reverse=True)
        top_items = scored[: min(top_k, 5)]

        watch_map = fetch_watch_options(
            self.db_path,
            [item["row"]["title_id"] for item in top_items],
            preferred_access=parsed.access_types,
        )

        results: list[dict[str, Any]] = []
        for rank, item in enumerate(top_items, 1):
            row = item["row"]
            tid = row["title_id"]
            watch_opts = watch_map.get(tid, [])
            as_of = watch_opts[0]["as_of"] if watch_opts else row["data_as_of"]
            results.append(
                {
                    "rank": rank,
                    "title_id": tid,
                    "title": row["title"],
                    "original_title": row["original_title"],
                    "type": row["type"],
                    "year": row["release_year"],
                    "language": row["language"],
                    "industry": row["industry"],
                    "runtime_min": row["runtime_min"],
                    "seasons": row["seasons"],
                    "episodes": row["episodes"],
                    "certification_in": row["certification_in"],
                    "rating": row["rating"],
                    "mood": row["mood"],
                    "themes": row["themes"],
                    "genres": row["genres"],
                    "hook": row["hook"],
                    "why_it_matches": _build_grounded_reason(row, watch_opts, parsed),
                    "where_to_watch": watch_opts,
                    "as_of": as_of,
                    "scores": item["scores"],
                }
            )

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return {
            "query": raw_query,
            "parsed": parsed,
            "candidate_count": len(candidates),
            "results": results,
            "relaxations": [] if results else suggest_relaxations(self.db_path, parsed),
            "latency_ms": elapsed_ms,
        }
