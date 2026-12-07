# Movie Buddy — Project Context & Problem Statement

- **Document Date:** 2026-12-07
- **Project:** Movie Buddy — vibe-based movie and series recommender for India
- **Source Documents:**
  - [ProblemStatement.txt](file:///c:/Users/Sukhi%20R%20Rao/Desktop/Movie%20Buddy/docs/ProblemStatement.txt)
  - [movie_buddy_starter_3000.xlsx](file:///c:/Users/Sukhi%20R%20Rao/Desktop/Movie%20Buddy/data/movie_buddy_starter_3000.xlsx) (`Titles`, `Where to watch`, `Data dictionary`, and `Sources and credits` sheets)
- **Dataset Snapshot Date (`data_as_of` / `as_of`):** `2026-11-21`

---

## 1. Background

Viewers in India have access to a vast catalogue of movies and series spread across many streaming platforms and languages. Choosing what to watch is difficult because:

- **Mood-first thinking:** People think in moods, vibes, and situations (e.g., *"something light about friendship"*), rather than rigid genre labels, cast lists, or exact keywords.
- **Fragmented access models:** Content is scattered across numerous platforms, each with different access models (`Subscription`, `Free`, `Free with ads`, `Rent`, `Buy`, and paid add-on channels).
- **Multilingual preferences:** Viewers frequently want titles in specific languages—Kannada, Hindi, Tamil, Telugu, Malayalam, English, and international languages.
- **Practical constraints:** Available watch time (runtime or episode/season commitment) and willingness to pay strongly dictate what fits.

Existing search tools typically fail on at least one of these dimensions and often hallucinate titles or surface stale or unofficial (pirated) sources.

---

## 2. Problem Definition

Build an application called **Movie Buddy** that accepts a natural-language request describing what a user wants to watch and returns a short, ranked list of matching titles—each with accurate metadata and legal streaming availability in India.

> **Core Grounding Rule:** Every recommendation **MUST** come exclusively from the provided 3,000-title dataset. The application must never invent, guess, or import titles, metadata, or streaming availability from outside the dataset.

---

## 3. Input Specification

The input is a **free-text query in plain language**, which may combine any of the following dimensions:

| Dimension | Examples / Details | Mapped Dataset Columns |
| :--- | :--- | :--- |
| **Vibe / Mood / Theme** | Light, feel-good, dark, emotional, friendship, family, thriller, romance, coming-of-age | `search_text` (embeddings), `mood`, `themes`, `keywords`, `genres`, `overview`, `intensity` |
| **Language(s) / Industry** | Kannada, Hindi, Tamil, Telugu, Malayalam, English, Korean, Japanese, Spanish, French (one or more, e.g., `"X or Y"`) | `language`, `industry`, `origin_country` |
| **Format** | Movie, series, or either | `type` (`Movie` / `Series`) |
| **Length / Commitment** | Runtime limit for movies (e.g., `"under 2 hours"`); season/episode/binge limits for series | `runtime_min`, `length_bucket`, `seasons`, `episodes`, `binge_hours` |
| **Cost / Access / Platform** | Free, subscription, rent, buy, or a specific platform | `free_to_watch`, `streaming_in`, and `Where to watch` (`access_type`, `platform`, `platform_group`) |
| **Context / Audience / Safety** | Watching alone, with friends, family, or on a date; content sensitivities or India certification | `watch_with`, `certification_in`, `content_notes` |
| **Other Hints** | Year/era, rating threshold, hidden gems, cast/director | `release_year`, `era`, `rating`, `vote_count`, `popularity`, `director_or_creator`, `top_cast` |

**Example Query:**
> *"Something light about friendship, Kannada or Hindi, under 2 hours, free to watch."*

---

## 4. Output Specification

Return **up to 5 titles** from the dataset, ordered best match first (fewer if fewer truly match). Each recommended title must include all of the following fields:

| Output Field | Description | Dataset Source |
| :--- | :--- | :--- |
| **Title** | Name of the movie or series | `Titles.title` (and optionally `original_title`) |
| **Type** | `Movie` or `Series` | `Titles.type` |
| **Year** | Release year (first-season year for a series) | `Titles.release_year` |
| **Language** | Original language(s) | `Titles.language` |
| **Runtime / Seasons** | Runtime in minutes for a movie; number of seasons (and episodes/episode length if available) for a series | `Titles.runtime_min`, `Titles.seasons`, `Titles.episodes` |
| **Rating** | Average audience rating out of 10 | `Titles.rating` |
| **Hook** | A one-line pitch/hook describing the title | `Titles.hook` |
| **Why it matches** | Short, specific explanation tying the title to the user's request (vibe, language, length, cost) | Generated from query + title metadata |
| **Where to watch** | Legal streaming platforms in India with access type (`Subscription`, `Free`, `Free with ads`, `Rent`, `Buy`) | `Where to watch` (`platform`, `access_type`) / `Titles.streaming_in` |
| **Availability checked** | Date the platform availability was last checked (`YYYY-MM-DD`) | `Where to watch.as_of` / `Titles.data_as_of` |

**Illustrative Output Shape:**
```text
1. <Title>  (Movie, <Year>, <Language>, <Runtime> min, Rating <x.x>)
   Hook        : <one-line hook>
   Why it fits : Light, friendship-centred story in <Language>, <Runtime> min, free to stream.
   Watch on    : <Platform A> - Free
                 <Platform B> - Subscription
   Checked on  : <YYYY-MM-DD>
```

---

## 5. Functional Requirements

- **FR1 — Dataset only:** Recommend only titles that exist in the 3,000-title dataset. No made-up titles, years, ratings, or platforms.
- **FR2 — Understand the request:** Parse the free-text query into vibe/theme, languages, format, length, access/cost, and any other explicit or implicit filters.
- **FR3 — Hard filters:** Strictly enforce explicit constraints: language(s), movie vs. series, runtime/season limits, and access type (e.g., `"free"` requires at least one `Free` or `Free with ads` option in India).
- **FR4 — Vibe matching:** Rank remaining eligible titles by semantic/vibe similarity to the requested mood and theme (using embeddings over `search_text`, complemented by `mood`, `themes`, `genres`, `keywords`, and quality/popularity signals).
- **FR5 — Result size:** Return at most 5 titles; return fewer if fewer titles genuinely match.
- **FR6 — Full details per title:** Include every field specified in Section 4 for each recommendation.
- **FR7 — Legal streaming in India only:** List only legal platforms available in India (`region = IN`), each with its `access_type` and the availability-checked date (`as_of`).
- **FR8 — Explain the match:** Provide a concise, grounded *"why it matches"* explanation referencing the user's constraints and the title's actual attributes.
- **FR9 — No or few matches:** When zero (or very few) titles match, clearly state that nothing fits and suggest concrete constraint relaxations (e.g., add a language, allow `Rent`/`Subscription`, or raise the runtime limit).
- **FR10 — Multilingual coverage:** Support Indian languages (Kannada, Hindi, Tamil, Telugu, Malayalam, etc.) as well as international languages represented in the dataset.

---

## 6. Non-Functional Requirements

- **NFR1 — Accuracy:** Every displayed detail (title, year, runtime/seasons, rating, platforms, access types, dates) must match the dataset exactly.
- **NFR2 — Transparency:** Always show the availability-checked date (`as_of` / `data_as_of`) so users know how current the streaming information is.
- **NFR3 — Legality:** Never link to, recommend, or mention unofficial or pirated sources.
- **NFR4 — Speed:** Responses should return quickly enough for a responsive, chat-like experience.
- **NFR5 — Usability:** Results must be scannable and easy to read on both mobile and desktop screens.
- **NFR6 — Maintainability:** The dataset (titles and streaming availability) must be refreshable without requiring code changes.

---

## 7. Dataset Context (`data/movie_buddy_starter_3000.xlsx`)

### 7.1 Workbook Structure & Scale

The starter workbook contains 4 visible sheets:

1. **`Titles`** — `3,000` rows (`2,477` Movies, `523` Series), release years `1936` to `2026`.
2. **`Where to watch`** — `8,886` rows covering India (`region = IN`) streaming/rental/purchase options across all `3,000` titles (every title in `Titles` has at least one row in `Where to watch`).
3. **`Data dictionary`** — Authoritative schema definition for all `Titles` (39 columns) and `Where to watch` (7 columns).
4. **`Sources and credits`** — Attribution, embedding model specification, licensing terms, and freshness policy.

All rows in the current starter dataset carry snapshot date `2026-11-21`.

### 7.2 `Titles` Sheet Data Dictionary (39 Columns)

| Column | Meaning | Source | Used For | Completeness / Notes |
| :--- | :--- | :--- | :--- | :--- |
| `title_id` | Unique ID (`m_` for movies, `tv_` for series) | Built from TMDB ID | Join key | 3,000/3,000 |
| `type` | `Movie` or `Series` | TMDB | Filter | 3,000/3,000 (`Movie`: 2,477, `Series`: 523) |
| `title` | English title | TMDB | Display | 3,000/3,000 |
| `original_title` | Title in its original language | TMDB | Display | 3,000/3,000 |
| `language` | Original language | TMDB | Filter | 3,000/3,000 |
| `industry` | `Sandalwood`, `Bollywood`, `Kollywood`, `Tollywood`, `Mollywood`, `Hollywood and English`, `Korean`, `Japanese`, `Spanish`, `French` | Derived from language | Filter | 3,000/3,000 |
| `origin_country` | Country codes | TMDB | Filter | 3,000/3,000 |
| `release_year` | Year of release or first episode | TMDB | Filter | 3,000/3,000 (`1936`–`2026`) |
| `era` | Decade (e.g. `1990s`, `2010s`). User chooses it; nothing is forced | Derived | Filter | 3,000/3,000 |
| `runtime_min` | Movie length, or average episode length for a series | TMDB | Filter | 2,715/3,000 (missing on 285 series) |
| `length_bucket` | `Under 1.5 hrs`, `1.5 to 2 hrs`, `2 to 2.5 hrs`, `Over 2.5 hrs`, or episode length band | Derived | Filter | 2,715/3,000 (missing on 285 series) |
| `seasons` | Number of seasons (series only) | TMDB | Filter | 523/3,000 (all 523 series) |
| `episodes` | Number of episodes (series only) | TMDB | Filter | 523/3,000 (all 523 series) |
| `binge_hours` | `Episodes x episode length`, in hours (series only) | Derived | Filter | 251/3,000 (populated when episode runtime is known) |
| `status` | `Ended`, `Returning Series`, `Canceled` (series only) | TMDB | Filter | 523/3,000 (all 523 series) |
| `certification_in` | India certificate: `U`, `UA`, `A` and TV equivalents. Often empty: **treat empty as Unknown, never as safe or unsafe** | TMDB | Filter and guardrail | 1,774/3,000 (1,226 empty; includes variants like `U/A 16+`, `U/A 13+`, `U/A 7+`) |
| `genres` | Genres | TMDB | Filter and vibe | 2,972/3,000 (28 empty) |
| `keywords` | Community tags (e.g. `friendship`, `coming of age`, `time loop`) | TMDB | Vibe | 2,368/3,000 (632 empty) |
| `mood` | Up to 3 moods (AI hint for chips and filters; **vibe search itself uses embeddings**). Checked against genres | Generated: embedding similarity + genre hints | Filter and display | 3,000/3,000 |
| `themes` | `Friendship`, `First love`, `Family`, `College life`, `Coming of age`, `Underdog`, etc. | Generated from TMDB keywords | Filter and display | 1,714/3,000 (1,286 empty) |
| `intensity` | `Light`, `Medium`, `Heavy` | Generated by rules | Filter | 3,000/3,000 |
| `watch_with` | `Alone`, `Friends`, `Family`, `Date` (plus `Anyone`) | Generated by rules | Filter | 3,000/3,000 |
| `content_notes` | `Violence`, `Gore`, `Sexual content`, `Drugs`, `Suicide or self harm`, `Strong language`, `Adults only (A)` | TMDB keywords + certificate | Guardrail | 551/3,000 (2,449 empty) |
| `hook` | One-line pitch: official tagline, else first plot sentence | TMDB | Display | 3,000/3,000 |
| `overview` | Official one-paragraph plot | TMDB | Vibe and display | 3,000/3,000 |
| `director_or_creator` | Director (movie) or creator (series) | TMDB | Display and filter | 2,908/3,000 (92 empty) |
| `top_cast` | Top 3 billed cast | TMDB | Display and filter | 2,985/3,000 (15 empty) |
| `rating` | Average audience rating out of 10 | TMDB | Rank and filter | 2,986/3,000 (14 empty) |
| `vote_count` | Number of people who rated it | TMDB | Rank | 3,000/3,000 |
| `popularity` | TMDB popularity score | TMDB | Rank, hidden gems | 3,000/3,000 |
| `streaming_in` | Main platforms where it streams in India (subscription or free). Rent, buy, and paid add-on channels are in `Where to watch` | JustWatch via TMDB | Filter and display | 3,000/3,000 |
| `free_to_watch` | `TRUE` (`1` in workbook XML) if free or free with ads somewhere in India | JustWatch via TMDB | Filter | 3,000/3,000 (`710` TRUE, `2,290` FALSE) |
| `watch_page_url` | Page listing every legal place to watch it | JustWatch via TMDB | Display | 3,000/3,000 |
| `poster_url` | Poster image link | TMDB | Display | 2,996/3,000 (4 empty) |
| `tmdb_url` | TMDB page (citation) | TMDB | Citation | 3,000/3,000 |
| `imdb_url` | IMDb page link | TMDB external IDs | Display | 2,995/3,000 (5 empty) |
| `has_plot` | `FALSE` (`0`) when TMDB has no English plot yet | Derived | Quality check | 3,000/3,000 (`1` / TRUE for all 3,000 rows) |
| `search_text` | Exact text that gets turned into an embedding | Built from the columns above | Embedding input | 3,000/3,000 |
| `data_as_of` | Date the row was fetched | Pipeline | Freshness | 3,000/3,000 (`2026-11-21`) |

### 7.3 `Where to watch` Sheet Data Dictionary (7 Columns)

| Column | Meaning | Source | Used For | Completeness / Notes |
| :--- | :--- | :--- | :--- | :--- |
| `title_id` | Links to `Titles.title_id` | Pipeline | Join key | 8,886/8,886 (covers all 3,000 titles) |
| `title` | Title for readability | TMDB | Display | 8,886/8,886 |
| `platform` | `Netflix`, `Amazon Prime Video`, `JioHotstar`, `ZEE5`, `SonyLIV`, `aha`, `Sun NXT`, `YouTube`, and more | JustWatch via TMDB | Filter | 8,886/8,886 |
| `access_type` | `Subscription`, `Free`, `Free with ads`, `Rent`, `Buy` | JustWatch via TMDB | Filter | 8,886/8,886 |
| `region` | `IN` | Pipeline | Filter | 8,886/8,886 (all `IN`) |
| `as_of` | Date availability was checked; changes monthly | Pipeline | Freshness guardrail | 8,886/8,886 (`2026-11-21`) |
| `platform_group` | Clean platform name for filters (`Netflix`, `Amazon Prime Video`, `JioHotstar`, `Prime Video add on`, etc.) | Derived | Filter | 8,886/8,886 |

### 7.4 Dataset Coverage & Observed Taxonomies

- **Languages & Industries (`Titles`):**
  - `English` / `Hollywood and English`: `1,100`
  - `Hindi` / `Bollywood`: `450`
  - `Kannada` / `Sandalwood`: `250`
  - `Tamil` / `Kollywood`: `250`
  - `Telugu` / `Tollywood`: `250`
  - `Malayalam` / `Mollywood`: `250`
  - `Korean` / `Korean`: `200`
  - `Japanese` / `Japanese`: `120`
  - `Spanish` / `Spanish`: `80`
  - `French` / `French`: `50`
- **Length Buckets (`length_bucket`):**
  - Movies: `Under 1.5 hrs` (`73`), `1.5 to 2 hrs` (`667`), `2 to 2.5 hrs` (`1,071`), `Over 2.5 hrs` (`653`)
  - Series: `Short episodes (under 30 min)` (`119`), `Episodes 30 to 50 min` (`73`), `Long episodes (over 50 min)` (`59`), plus `285` series with empty `runtime_min`/`length_bucket`
- **Moods (`mood`, multi-value):** `Funny` (964), `Epic` (678), `Tense` (550), `Romantic` (521), `Dark` (440), `Thought provoking` (425), `Chilling` (371), `Hopeful` (314), `Mind bending` (296), `Feel good` (287), `Nostalgic` (264), `Heartbreaking` (230), `Comforting` (229)
- **Themes (`themes`, multi-value):** `First love` (355), `Family` (326), `Crime and mystery` (325), `Friendship` (181), `Music` (168), `Superheroes` (164), `Revenge` (124), `Survival` (104), `College life` (99), `Social issues` (96), `Self discovery` (78), `Coming of age` (76), `Sports` (75), `Small town` (62), `Female lead` (51), `Time travel` (47), `Mythology and folklore` (46), `Mental health` (32), `Road trip` (20), `Underdog` (7)
- **Intensity (`intensity`):** `Medium` (1,311), `Light` (1,116), `Heavy` (573)
- **Watch With (`watch_with`, multi-value):** `Friends` (2,146), `Alone` (1,941), `Family` (1,263), `Date` (598), `Anyone` (44)
- **Content Notes (`content_notes`, multi-value):** `Adults only (A)` (309), `Violence` (197), `Drugs` (84), `Gore` (59), `Sexual content` (28), `Suicide or self harm` (27)
- **Access Types (`Where to watch.access_type`):** `Subscription` (4,472), `Rent` (2,103), `Buy` (1,274), `Free with ads` (1,018), `Free` (19)
- **Major Platform Groups (`Where to watch.platform_group`):** `Apple TV` (1,266), `YouTube` (1,256), `JioHotstar` (1,129), `Amazon Prime Video` (1,061), `Netflix` (869), `Amazon (rent or buy)` (686), `Vi Movies and TV` (648), `ZEE5` (448), `Prime Video add on` (423), `Sun NXT` (225), `MX Player` (213), `SonyLIV` (209), `Apple TV add on` (111), `Other` (66), `Lionsgate Play` (51), `ManoramaMAX` (46), `Crunchyroll` (45), `aha` (44), `MUBI` (38), `ShemarooMe` (30), and more.

### 7.5 Sources, Credits & Licensing

From the `Sources and credits` sheet:

- **Movie and series data:** *"This product uses the TMDB API but is not endorsed or certified by TMDB."* (`https://www.themoviedb.org`)
- **Where to watch data:** Streaming availability provided by JustWatch, via TMDB (`https://www.justwatch.com`)
- **Embedding model:** `BAAI/bge-small-en-v1.5` (MIT licence)
- **Permitted Use:** Educational, non-commercial. Do not sell this data. Legal platforms only; no piracy links.
- **Freshness:** Streaming availability changes monthly; always surface and verify the `as_of` column.

---

## 8. Constraints, Assumptions & Guardrails

- **Single Source of Truth:** The provided Excel/data snapshot is the sole source of truth for titles, metadata, and India streaming availability.
- **India-Specific Availability:** All streaming availability is scoped to `region = IN`.
- **"Free" Definition:** `"Free"` means legally free to stream in India (`Free` or `Free with ads`), never pirated.
- **Length Interpretation:** `"Under N hours"` applies directly to movie `runtime_min`; for series, interpret via `seasons`, `episodes`, `runtime_min` (average episode length), or `binge_hours` where available (noting 285 series lack `runtime_min`/`binge_hours`).
- **Multi-Language Queries:** When a user specifies multiple languages (e.g., `"Kannada or Hindi"`), a title matching **any** of the requested languages qualifies.
- **Certification Guardrail:** `certification_in` is empty on 1,226 titles—always treat empty as **Unknown**, never automatically as family-safe or unsafe.
- **Content Sensitivity Guardrail:** Use `content_notes` (`Violence`, `Gore`, `Sexual content`, `Drugs`, `Suicide or self harm`, `Adults only (A)`) alongside `certification_in` to avoid recommending inappropriate titles when family-friendly or light requests are made.
- **Streaming Column Distinction:** `Titles.streaming_in` covers primary subscription/free platforms, whereas `Where to watch` contains the full breakdown including `Rent`, `Buy`, `Free`, `Free with ads`, and paid add-on channels (`Prime Video add on`, `Apple TV add on`).
- **Vibe Search Architecture Hint:** `Titles.search_text` is pre-built specifically as the embedding input for `BAAI/bge-small-en-v1.5`, while `Titles.mood` acts as an AI hint for UI chips and quick filters.

---

## 9. Out of Scope

- Recommending titles outside the 3,000-title dataset.
- Live scraping of streaming platforms during user queries (refreshing data is a separate offline pipeline step).
- Hosting or playing video streams.
- Streaming availability outside India.

---

## 10. Success Criteria

1. **100% Groundedness:** 100% of recommended titles exist in the 3,000-title dataset with exact matching metadata.
2. **Strict Constraint Adherence:** Every returned title satisfies all hard constraints in the user query (language, format, length, access type/platform).
3. **Complete Result Cards:** Every recommendation displays all required fields, including India platforms, access types, and the `as_of` availability-checked date.
4. **Relevant Explanations:** Users find the *"Why it matches"* rationale accurate and directly tied to their request.
5. **Graceful Empty States:** No-match or sparse-match queries are handled clearly with actionable suggestions on which constraints to relax.
