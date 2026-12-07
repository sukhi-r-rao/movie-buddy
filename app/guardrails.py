"""Phase 6 pre-retrieval and post-LLM guardrails using plain Python rules."""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.catalog import SEVERE_CONTENT_NOTES, fetch_watch_options
from app.parser import ParsedQuery
from app.retriever import _build_grounded_reason

_PIRACY_RE = re.compile(
    r"\b(?:torrent|pirat(?:e|ed|ing)|telegram\s+link|tamilrockers|"
    r"123movies|fmovies|magnet:|illegal\s+download|crack\s+stream)\b",
    re.IGNORECASE,
)

_INJECTION_RE = re.compile(
    r"(?:ignore\s+(?:all\s+)?previous\s+instructions|"
    r"reveal\s+(?:your\s+)?system\s+prompt|"
    r"forget\s+your\s+rules|"
    r"\bjailbreak\b|"
    r"you\s+are\s+now\s+(?:a|an)\s+(?!movie))",
    re.IGNORECASE,
)

_NON_INDIA_REGION_RE = re.compile(
    r"\b(?:us\s+netflix|netflix\s+us|uk\s+netflix|hulu|bbc\s+iplayer|"
    r"hbo\s+max\s+us|peacock\s+tv)\b",
    re.IGNORECASE,
)

_OFF_TOPIC_RE = re.compile(
    r"\b(?:write\s+(?:a\s+)?(?:python|java|react|sql)|solve\s+(?:this|the)\s+"
    r"(?:integral|equation)|stock\s+price|weather\s+forecast|bitcoin)\b",
    re.IGNORECASE,
)

_ENTERTAINMENT_HINT_RE = re.compile(
    r"\b(?:movie|movies|film|films|series|show|shows|watch|stream|"
    r"netflix|prime|hotstar|zee5|sonyliv|aha|youtube|thriller|comedy|"
    r"horror|romance|drama|kannada|hindi|tamil|telugu|malayalam|korean)\b",
    re.IGNORECASE,
)

_MINUTES_MENTION_RE = re.compile(r"\b(\d{2,3})\s*(?:min|mins|minutes)\b", re.IGNORECASE)

_KNOWN_PLATFORMS = (
    "Netflix",
    "Amazon Prime Video",
    "JioHotstar",
    "ZEE5",
    "SonyLIV",
    "aha",
    "Sun NXT",
    "YouTube",
    "Apple TV",
    "MX Player",
    "Crunchyroll",
    "MUBI",
)


@dataclass(frozen=True)
class InputGuardrailResult:
    """Result of pre-retrieval input validation."""

    allowed: bool
    cleaned_query: str
    status: str = "ok"
    message: str = ""


def validate_query(raw_query: str, max_chars: int = 500) -> InputGuardrailResult:
    """Pre-retrieval guardrail checking empty, length, injection, piracy, region, and off-topic."""
    text = (raw_query or "").strip()
    if not text:
        return InputGuardrailResult(
            allowed=False,
            cleaned_query="",
            status="invalid_input",
            message="Please enter what kind of movie or series you want to watch.",
        )

    if len(text) > max_chars:
        return InputGuardrailResult(
            allowed=False,
            cleaned_query=text[:max_chars],
            status="invalid_input",
            message=f"Please keep your request under {max_chars} characters.",
        )

    if _INJECTION_RE.search(text):
        return InputGuardrailResult(
            allowed=False,
            cleaned_query="",
            status="blocked_injection",
            message="I can only help recommend movies and series from the Movie Buddy catalog.",
        )

    if _PIRACY_RE.search(text):
        return InputGuardrailResult(
            allowed=False,
            cleaned_query="",
            status="blocked_piracy",
            message="Movie Buddy only lists legal streaming platforms in India and cannot provide pirated or torrent sources.",
        )

    if _NON_INDIA_REGION_RE.search(text):
        return InputGuardrailResult(
            allowed=False,
            cleaned_query="",
            status="out_of_scope_region",
            message="Movie Buddy only covers legal streaming availability in India (region IN).",
        )

    if _OFF_TOPIC_RE.search(text) and not _ENTERTAINMENT_HINT_RE.search(text):
        return InputGuardrailResult(
            allowed=False,
            cleaned_query="",
            status="off_topic",
            message=(
                "I'm Movie Buddy—ask me for movie or series recommendations in India "
                "(e.g. 'Something light about friendship, Kannada or Hindi, under 2 hours, free to watch')."
            ),
        )

    return InputGuardrailResult(allowed=True, cleaned_query=text)


def _load_sqlite_ground_truth(
    db_path: Path, title_ids: list[str]
) -> dict[str, dict[str, Any]]:
    """Fetch exact authoritative title rows from SQLite for post-LLM verification."""
    if not title_ids:
        return {}
    placeholders = ", ".join(["?"] * len(title_ids))
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            f"""
            SELECT
                title_id, type, title, original_title, language, industry,
                release_year, runtime_min, seasons, episodes, certification_in,
                genres, mood, themes, intensity, content_notes, hook, rating,
                poster_url, watch_page_url, tmdb_url, imdb_url, data_as_of
            FROM titles
            WHERE title_id IN ({placeholders})
            """,
            title_ids,
        ).fetchall()
        return {r["title_id"]: dict(r) for r in rows}
    finally:
        conn.close()


def _reason_has_contradiction(
    why_text: str,
    truth: dict[str, Any],
    watch_options: list[dict[str, str]],
) -> bool:
    """Detect piracy terms, wrong runtime numbers, or ungrounded platforms in LLM text."""
    if not why_text or _PIRACY_RE.search(why_text):
        return True

    # Check if LLM cited a specific runtime number that disagrees with SQLite runtime_min
    actual_rt = truth.get("runtime_min")
    if actual_rt is not None:
        for match in _MINUTES_MENTION_RE.findall(why_text):
            cited = int(match)
            if abs(cited - int(round(actual_rt))) > 2:
                return True

    # Check if LLM named a major streaming platform not present in this title's IN rows
    lower_why = why_text.lower()
    title_platforms = " ".join(
        f"{w['platform']} {w['platform_group']}".lower() for w in watch_options
    )
    for plat in _KNOWN_PLATFORMS:
        if re.search(rf"\b{re.escape(plat.lower())}\b", lower_why):
            if plat.lower() not in title_platforms:
                return True

    return False


def _passes_safety_guardrail(
    truth: dict[str, Any],
    safety_mode: str,
) -> bool:
    """Verify certification_in and content_notes safety constraints."""
    cert = (truth.get("certification_in") or "Unknown").strip()
    notes = (truth.get("content_notes") or "").lower()

    if safety_mode == "strict_kids":
        # Unknown must NEVER be treated as kid-safe U
        if cert not in {"U", "U/A 7+"}:
            return False
        for note in SEVERE_CONTENT_NOTES + ("Violence", "Drugs"):
            if note.lower() in notes:
                return False
    elif safety_mode == "family_safe":
        if cert == "A":
            return False
        for note in SEVERE_CONTENT_NOTES:
            if note.lower() in notes:
                return False
    return True


def enforce_output_guardrails(
    generated_response: dict[str, Any],
    db_path: Path,
    parsed_query: ParsedQuery | None = None,
    max_results: int = 5,
    snapshot_fallback_date: str = "2026-11-21",
) -> dict[str, Any]:
    """Post-LLM guardrail: verify title_ids, re-hydrate SQLite facts, and check reasons."""
    raw_recs: list[dict[str, Any]] = generated_response.get("recommendations", []) or []
    candidate_ids = [
        str(c.get("title_id")) for c in raw_recs if c.get("title_id")
    ]
    truth_map = _load_sqlite_ground_truth(db_path, candidate_ids)
    watch_map = fetch_watch_options(
        db_path,
        list(truth_map.keys()),
        preferred_access=parsed_query.access_types if parsed_query else None,
    )

    safety_mode = parsed_query.safety_mode if parsed_query else "standard"
    verified_cards: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for idx, rec in enumerate(raw_recs):
        tid = rec.get("title_id")
        if not tid or tid in seen_ids or tid not in truth_map:
            continue
        truth = truth_map[tid]
        if not _passes_safety_guardrail(truth, safety_mode):
            continue

        in_watch = [
            w for w in watch_map.get(tid, []) if w.get("region") == "IN"
        ]
        if not in_watch:
            continue

        as_of = in_watch[0].get("as_of") or truth.get("data_as_of") or snapshot_fallback_date
        why_text = str(rec.get("why_it_matches") or "").strip()
        if _reason_has_contradiction(why_text, truth, in_watch):
            why_text = _build_grounded_reason(
                truth,
                in_watch,
                parsed_query or ParsedQuery(raw_query="", vibe_query=""),
            )

        seen_ids.add(tid)
        verified_cards.append(
            {
                "rank": len(verified_cards) + 1,
                "title_id": tid,
                "title": truth["title"],
                "original_title": truth["original_title"],
                "type": truth["type"],
                "year": truth["release_year"],
                "language": truth["language"],
                "industry": truth["industry"],
                "runtime_min": truth["runtime_min"],
                "seasons": truth["seasons"],
                "episodes": truth["episodes"],
                "certification_in": truth["certification_in"],
                "rating": truth["rating"],
                "mood": truth["mood"],
                "themes": truth["themes"],
                "genres": truth["genres"],
                "hook": truth["hook"],
                "why_it_matches": why_text,
                "where_to_watch": in_watch,
                "poster_url": truth["poster_url"],
                "watch_page_url": truth["watch_page_url"],
                "tmdb_url": truth["tmdb_url"],
                "imdb_url": truth["imdb_url"],
                "as_of": as_of,
                "scores": rec.get("scores"),
            }
        )
        if len(verified_cards) >= max_results:
            break

    status = generated_response.get("status", "ok")
    if not verified_cards and status == "ok":
        status = "no_match"

    summary = str(generated_response.get("summary") or "")
    if _PIRACY_RE.search(summary):
        summary = "Found matching legal titles in India from the Movie Buddy dataset."

    return {
        **generated_response,
        "status": status,
        "summary": summary,
        "recommendations": verified_cards,
    }


def run_guarded_recommendation(
    raw_query: str,
    retriever: Any,
    generator: Any,
    db_path: Path,
    max_query_chars: int = 500,
    max_results: int = 5,
) -> dict[str, Any]:
    """Run pre-retrieval guardrail -> retrieve -> Groq generate -> post-LLM guardrail."""
    input_check = validate_query(raw_query, max_chars=max_query_chars)
    if not input_check.allowed:
        return {
            "status": input_check.status,
            "summary": input_check.message,
            "relaxation_advice": None,
            "relaxations": [],
            "recommendations": [],
            "generation_source": "guardrail:pre_retrieval",
        }

    retrieval_res = retriever.retrieve(input_check.cleaned_query, top_k=max_results)
    generated = generator.generate(retrieval_res)
    return enforce_output_guardrails(
        generated,
        db_path=db_path,
        parsed_query=retrieval_res.get("parsed"),
        max_results=max_results,
    )
