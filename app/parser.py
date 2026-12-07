"""Deterministic natural-language query parser for Movie Buddy (Phase 4)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

LANGUAGE_SYNONYMS: dict[str, str] = {
    "kannada": "Kannada",
    "sandalwood": "Kannada",
    "hindi": "Hindi",
    "bollywood": "Hindi",
    "tamil": "Tamil",
    "kollywood": "Tamil",
    "telugu": "Telugu",
    "tollywood": "Telugu",
    "malayalam": "Malayalam",
    "mollywood": "Malayalam",
    "english": "English",
    "hollywood": "English",
    "korean": "Korean",
    "k-drama": "Korean",
    "kdrama": "Korean",
    "japanese": "Japanese",
    "spanish": "Spanish",
    "french": "French",
}

PLATFORM_SYNONYMS: dict[str, str] = {
    "netflix": "Netflix",
    "amazon prime video": "Amazon Prime Video",
    "amazon prime": "Amazon Prime Video",
    "prime video": "Amazon Prime Video",
    "jiohotstar": "JioHotstar",
    "jio hotstar": "JioHotstar",
    "hotstar": "JioHotstar",
    "zee5": "ZEE5",
    "sonyliv": "SonyLIV",
    "sony liv": "SonyLIV",
    "aha": "aha",
    "sun nxt": "Sun NXT",
    "sunnxt": "Sun NXT",
    "youtube": "YouTube",
    "apple tv": "Apple TV",
    "mx player": "MX Player",
    "crunchyroll": "Crunchyroll",
    "mubi": "MUBI",
    "lionsgate play": "Lionsgate Play",
    "manoramamax": "ManoramaMAX",
    "shemaroome": "ShemarooMe",
    "vi movies and tv": "Vi Movies and TV",
}

MOOD_KEYWORDS: dict[str, str] = {
    "funny": "Funny",
    "comedy": "Funny",
    "hilarious": "Funny",
    "epic": "Epic",
    "tense": "Tense",
    "suspense": "Tense",
    "thriller": "Tense",
    "romantic": "Romantic",
    "romance": "Romantic",
    "love": "Romantic",
    "dark": "Dark",
    "gritty": "Dark",
    "thought provoking": "Thought provoking",
    "thought-provoking": "Thought provoking",
    "chilling": "Chilling",
    "scary": "Chilling",
    "spooky": "Chilling",
    "creepy": "Chilling",
    "hopeful": "Hopeful",
    "uplifting": "Hopeful",
    "inspiring": "Hopeful",
    "mind bending": "Mind bending",
    "mind-bending": "Mind bending",
    "twist": "Mind bending",
    "feel good": "Feel good",
    "feel-good": "Feel good",
    "heartwarming": "Feel good",
    "nostalgic": "Nostalgic",
    "heartbreaking": "Heartbreaking",
    "sad": "Heartbreaking",
    "emotional": "Heartbreaking",
    "comforting": "Comforting",
    "cozy": "Comforting",
}

THEME_KEYWORDS: dict[str, str] = {
    "friendship": "Friendship",
    "friends": "Friendship",
    "first love": "First love",
    "family": "Family",
    "crime": "Crime and mystery",
    "mystery": "Crime and mystery",
    "music": "Music",
    "musical": "Music",
    "superhero": "Superheroes",
    "superheroes": "Superheroes",
    "revenge": "Revenge",
    "survival": "Survival",
    "college": "College life",
    "social": "Social issues",
    "self discovery": "Self discovery",
    "coming of age": "Coming of age",
    "coming-of-age": "Coming of age",
    "sports": "Sports",
    "small town": "Small town",
    "female lead": "Female lead",
    "time travel": "Time travel",
    "mythology": "Mythology and folklore",
    "folklore": "Mythology and folklore",
    "mental health": "Mental health",
    "road trip": "Road trip",
    "underdog": "Underdog",
}

GENRE_ALIASES: dict[str, str] = {
    "horror": "Horror",
    "comedy": "Comedy",
    "thriller": "Thriller",
    "action": "Action",
    "drama": "Drama",
    "romance": "Romance",
    "sci-fi": "Science Fiction",
    "science fiction": "Science Fiction",
    "scifi": "Science Fiction",
    "animation": "Animation",
    "animated": "Animation",
    "anime": "Animation",
    "documentary": "Documentary",
    "mystery": "Mystery",
    "crime": "Crime",
    "fantasy": "Fantasy",
    "adventure": "Adventure",
}

_RUNTIME_HOURS_RE = re.compile(
    r"\b(?:under|less than|below|within|max|up to)\s+(\d+(?:\.\d+)?)\s*(?:hours?|hrs?|hr)\b",
    re.IGNORECASE,
)
_RUNTIME_MINS_RE = re.compile(
    r"\b(?:under|less than|below|within|max|up to)\s+(\d+)\s*(?:minutes?|mins?|min)\b",
    re.IGNORECASE,
)
_SEASONS_RE = re.compile(
    r"\b(?:under|less than|max|up to)?\s*(\d+)\s*seasons?\b", re.IGNORECASE
)
_EPISODES_RE = re.compile(
    r"\b(?:under|less than|max|up to)?\s*(\d+)\s*episodes?\b", re.IGNORECASE
)
_ERA_RE = re.compile(r"\b(19\d0|20\d0)s\b", re.IGNORECASE)
_SHORT_DECADE_RE = re.compile(r"\b([5-9]0)s\b", re.IGNORECASE)
_AFTER_YEAR_RE = re.compile(r"\b(?:after|since|from)\s+(19\d{2}|20\d{2})\b", re.IGNORECASE)
_BEFORE_YEAR_RE = re.compile(r"\b(?:before|until|pre[-\s]?)(19\d{2}|20\d{2})\b", re.IGNORECASE)
_MIN_RATING_RE = re.compile(
    r"\b(?:rating\s*(?:above|over|>=|>|at least)?|rated)\s*(\d+(?:\.\d+)?)\s*\+?",
    re.IGNORECASE,
)


@dataclass
class ParsedQuery:
    """Structured representation of a user's natural-language movie/series request."""

    raw_query: str
    vibe_query: str
    languages: list[str] = field(default_factory=list)
    title_type: str | None = None
    max_runtime_min: float | None = None
    max_seasons: int | None = None
    max_episodes: int | None = None
    access_types: list[str] = field(default_factory=list)
    platforms: list[str] = field(default_factory=list)
    era: str | None = None
    min_year: int | None = None
    max_year: int | None = None
    min_rating: float | None = None
    intensity: str | None = None
    watch_with: str | None = None
    moods: list[str] = field(default_factory=list)
    themes: list[str] = field(default_factory=list)
    genres: list[str] = field(default_factory=list)
    excluded_genres: list[str] = field(default_factory=list)
    excluded_platforms: list[str] = field(default_factory=list)
    excluded_content_notes: list[str] = field(default_factory=list)
    safety_mode: str = "standard"  # "standard" | "family_safe" | "strict_kids"
    popularity_bias: str = "balanced"  # "balanced" | "hidden_gem" | "popular"


def _dedup_preserve(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def parse_query(
    raw_query: str,
    vocabularies: dict[str, list[str]] | None = None,
) -> ParsedQuery:
    """Parse a free-text Movie Buddy query into hard constraints and vibe text."""
    text = (raw_query or "").strip()
    lower = text.lower()
    vibe = text

    # 1. Negations first so excluded terms don't get added as positive filters
    excluded_genres: list[str] = []
    excluded_platforms: list[str] = []
    excluded_notes: list[str] = []

    for alias, genre in GENRE_ALIASES.items():
        if re.search(rf"\b(?:no|not|without|exclude)\s+{re.escape(alias)}\b", lower):
            excluded_genres.append(genre)
            vibe = re.sub(
                rf"\b(?:no|not|without|exclude)\s+{re.escape(alias)}\b",
                " ",
                vibe,
                flags=re.IGNORECASE,
            )

    for alias, plat in PLATFORM_SYNONYMS.items():
        if re.search(rf"\b(?:no|not|without|exclude)\s+{re.escape(alias)}\b", lower):
            excluded_platforms.append(plat)
            vibe = re.sub(
                rf"\b(?:no|not|without|exclude)\s+{re.escape(alias)}\b",
                " ",
                vibe,
                flags=re.IGNORECASE,
            )

    for kw, note in (
        ("gore", "Gore"),
        ("violence", "Violence"),
        ("violent", "Violence"),
        ("sexual", "Sexual content"),
        ("drugs", "Drugs"),
        ("suicide", "Suicide or self harm"),
    ):
        if re.search(rf"\b(?:no|not|without|avoid)\s+{kw}\b", lower):
            excluded_notes.append(note)

    # 2. Languages & industry aliases (OR semantics)
    languages: list[str] = []
    for alias, lang in LANGUAGE_SYNONYMS.items():
        if re.search(rf"\b{re.escape(alias)}\b", lower):
            languages.append(lang)
            vibe = re.sub(rf"\b{re.escape(alias)}\b", " ", vibe, flags=re.IGNORECASE)

    # 3. Format (Movie vs Series)
    title_type: str | None = None
    has_movie = bool(re.search(r"\b(?:movies?|films?)\b", lower)) and not bool(
        re.search(r"\b(?:not a movie|no movies?)\b", lower)
    )
    has_series = bool(
        re.search(r"\b(?:series|shows?|tv|k-drama|kdrama|miniseries|mini-series)\b", lower)
    ) and not bool(re.search(r"\b(?:not a series|no series)\b", lower))

    if has_series and not has_movie:
        title_type = "Series"
    elif has_movie and not has_series:
        title_type = "Movie"

    for pat in (
        r"\b(?:movies?|films?|series|shows?|miniseries|mini-series|k-drama|kdrama)\b",
    ):
        vibe = re.sub(pat, " ", vibe, flags=re.IGNORECASE)

    # 4. Length constraints
    max_runtime_min: float | None = None
    m_hrs = _RUNTIME_HOURS_RE.search(lower)
    m_mins = _RUNTIME_MINS_RE.search(lower)
    if m_hrs:
        max_runtime_min = round(float(m_hrs.group(1)) * 60.0, 1)
        vibe = _RUNTIME_HOURS_RE.sub(" ", vibe)
    elif m_mins:
        max_runtime_min = float(m_mins.group(1))
        vibe = _RUNTIME_MINS_RE.sub(" ", vibe)
    elif re.search(r"\bshort\s+(?:movie|film)\b", lower):
        max_runtime_min = 95.0

    max_seasons: int | None = None
    m_seas = _SEASONS_RE.search(lower)
    if m_seas:
        max_seasons = int(m_seas.group(1))
        vibe = _SEASONS_RE.sub(" ", vibe)

    max_episodes: int | None = None
    m_eps = _EPISODES_RE.search(lower)
    if m_eps:
        max_episodes = int(m_eps.group(1))
        vibe = _EPISODES_RE.sub(" ", vibe)

    # 5. Access & platforms
    access_types: list[str] = []
    if re.search(r"\b(?:free to watch|free to stream|free|without paying)\b", lower):
        access_types.extend(["Free", "Free with ads"])
        vibe = re.sub(
            r"\b(?:free to watch|free to stream|free|without paying)\b",
            " ",
            vibe,
            flags=re.IGNORECASE,
        )
    if re.search(r"\bsubscription\b", lower):
        access_types.append("Subscription")
        vibe = re.sub(r"\bsubscription\b", " ", vibe, flags=re.IGNORECASE)
    if re.search(r"\brent\b", lower):
        access_types.append("Rent")
    if re.search(r"\bbuy\b", lower):
        access_types.append("Buy")

    platforms: list[str] = []
    for alias in sorted(PLATFORM_SYNONYMS.keys(), key=len, reverse=True):
        plat = PLATFORM_SYNONYMS[alias]
        if plat in excluded_platforms:
            continue
        if re.search(rf"\b{re.escape(alias)}\b", lower):
            platforms.append(plat)
            vibe = re.sub(rf"\b(?:on\s+)?{re.escape(alias)}\b", " ", vibe, flags=re.IGNORECASE)

    # 6. Era / Year / Rating
    era: str | None = None
    m_era = _ERA_RE.search(lower)
    if m_era:
        era = f"{m_era.group(1)}s"
    else:
        m_short = _SHORT_DECADE_RE.search(lower)
        if m_short:
            era = f"19{m_short.group(1)}s"

    min_year: int | None = None
    max_year: int | None = None
    if m_after := _AFTER_YEAR_RE.search(lower):
        min_year = int(m_after.group(1))
    if m_before := _BEFORE_YEAR_RE.search(lower):
        max_year = int(m_before.group(1))

    min_rating: float | None = None
    if m_rat := _MIN_RATING_RE.search(lower):
        val = float(m_rat.group(1))
        if 1.0 <= val <= 10.0:
            min_rating = val

    # 7. Intensity, Watch With, Safety, Moods, Themes, Popularity
    intensity: str | None = None
    if re.search(r"\b(?:light|feel[- ]good|gentle|breezy|easygoing)\b", lower):
        intensity = "Light"
    elif re.search(r"\b(?:heavy|brutal|bleak|intense)\b", lower):
        intensity = "Heavy"

    watch_with: str | None = None
    safety_mode = "standard"
    if re.search(r"\b(?:kids?|children|u[- ]?rated)\b", lower):
        watch_with = "Family"
        safety_mode = "strict_kids"
    elif re.search(r"\b(?:family|parents)\b", lower):
        watch_with = "Family"
        safety_mode = "family_safe"
    elif re.search(r"\bdate\b", lower):
        watch_with = "Date"
    elif re.search(r"\b(?:alone|solo)\b", lower):
        watch_with = "Alone"
    elif re.search(r"\bfriends\b", lower) and "about friendship" not in lower:
        watch_with = "Friends"

    if intensity == "Light" and safety_mode == "standard":
        safety_mode = "family_safe"

    moods = [
        mood for kw, mood in MOOD_KEYWORDS.items() if re.search(rf"\b{re.escape(kw)}\b", lower)
    ]
    themes = [
        theme for kw, theme in THEME_KEYWORDS.items() if re.search(rf"\b{re.escape(kw)}\b", lower)
    ]
    genres = [
        genre
        for alias, genre in GENRE_ALIASES.items()
        if genre not in excluded_genres and re.search(rf"\b{re.escape(alias)}\b", lower)
    ]

    popularity_bias = "balanced"
    if re.search(r"\b(?:hidden gems?|underrated|lesser[- ]known)\b", lower):
        popularity_bias = "hidden_gem"
    elif re.search(r"\b(?:popular|trending|blockbuster|hit)\b", lower):
        popularity_bias = "popular"

    # Clean boilerplate connectors from remaining vibe string
    vibe = re.sub(
        r"\b(?:something|watch|to watch|looking for|recommend|suggest|give me|please|or|and|in|on|with|under|for|a|an|the)\b",
        " ",
        vibe,
        flags=re.IGNORECASE,
    )
    vibe = re.sub(r"[,.;:!?/]+", " ", vibe)
    vibe = re.sub(r"\s+", " ", vibe).strip()

    # Validate against manifest vocabularies if provided
    if vocabularies:
        allowed_langs = set(vocabularies.get("languages", []))
        if allowed_langs:
            languages = [lang for lang in languages if lang in allowed_langs]
        allowed_plats = set(vocabularies.get("platform_groups", []))
        if allowed_plats:
            platforms = [p for p in platforms if p in allowed_plats]

    return ParsedQuery(
        raw_query=text,
        vibe_query=vibe,
        languages=_dedup_preserve(languages),
        title_type=title_type,
        max_runtime_min=max_runtime_min,
        max_seasons=max_seasons,
        max_episodes=max_episodes,
        access_types=_dedup_preserve(access_types),
        platforms=_dedup_preserve(platforms),
        era=era,
        min_year=min_year,
        max_year=max_year,
        min_rating=min_rating,
        intensity=intensity,
        watch_with=watch_with,
        moods=_dedup_preserve(moods),
        themes=_dedup_preserve(themes),
        genres=_dedup_preserve(genres),
        excluded_genres=_dedup_preserve(excluded_genres),
        excluded_platforms=_dedup_preserve(excluded_platforms),
        excluded_content_notes=_dedup_preserve(excluded_notes),
        safety_mode=safety_mode,
        popularity_bias=popularity_bias,
    )
