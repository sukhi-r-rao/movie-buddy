# Movie Buddy — System Architecture

- **Document Date:** 2026-12-07
- **Source Context:** [problemStatement.md](file:///c:/Users/Sukhi%20R%20Rao/Desktop/Movie%20Buddy/docs/problemStatement.md)
- **Primary Dataset:** [movie_buddy_starter_3000.xlsx](file:///c:/Users/Sukhi%20R%20Rao/Desktop/Movie%20Buddy/data/movie_buddy_starter_3000.xlsx) (`3,000` titles, `8,886` India streaming rows, `as_of = 2026-11-21`)
- **Embedding Model:** `BAAI/bge-small-en-v1.5` (MIT licence, local/free)

---

## 1. Architecture Overview (Offline vs. Online Split)

Movie Buddy is split into two decoupled pipelines so that heavy data validation and embedding generation happen **offline** at dataset refresh time (`NFR6`), while **online** user queries stay fast, deterministic on hard constraints, and strictly grounded in the 3,000-title catalogue (`FR1`, `NFR1`, `NFR4`).

```mermaid
flowchart LR
    subgraph sg_offline["Offline Ingestion Pipeline"]
        direction TB
        XLSX["Excel Workbook<br/>movie_buddy_starter_3000.xlsx<br/>Titles + Where to watch"]
        INGEST["Validate, Normalize &<br/>Build Indexes"]
        EMBED["Encode search_text<br/>BAAI/bge-small-en-v1.5"]
        XLSX --> INGEST --> EMBED
    end

    subgraph sg_store["Local Read-Optimized Store"]
        direction TB
        SQLITE[("SQLite Catalog DB<br/>titles (3,000) +<br/>where_to_watch (8,886)")]
        VEC[("Vector Index<br/>3,000 x 384-d<br/>L2-normalized embeddings")]
        META["Dataset Manifest<br/>data_as_of / as_of<br/>& taxonomy vocab"]
    end

    subgraph sg_online["Online Retrieval Pipeline"]
        direction TB
        QUERY["User Free-Text Query<br/>Vibe + Language + Format<br/>+ Length + Cost"]
        PARSE["Query Parser<br/>Extract Hard Filters<br/>& Vibe Text"]
        FILTER["Hard Filter Gate<br/>SQLite Metadata &<br/>India Availability"]
        RANK["Semantic Vibe Search<br/>& Hybrid Scoring"]
        FORMAT["Grounded Assembler<br/>Up to 5 Cards + Why It Fits<br/>or Relaxation Hints"]
        QUERY --> PARSE --> FILTER --> RANK --> FORMAT
    end

    INGEST --> SQLITE
    INGEST --> META
    EMBED --> VEC
    SQLITE --> FILTER
    VEC --> RANK
    META --> PARSE
    SQLITE --> FORMAT
```

### Design Principles

1. **Strict Dataset Grounding (`FR1`, `NFR1`):** All displayed fields (`title`, `release_year`, `runtime_min`, `seasons`, `rating`, `hook`, `platform`, `access_type`, `as_of`) are read directly from the ingested SQLite tables—never generated from model memory.
2. **Filter Before Semantic Rank (`FR3`, `FR4`):** Explicit constraints (`language`, `type`, `runtime_min`, `access_type`, `platform_group`, guardrails) are enforced deterministically in SQL before ranking remaining candidates by vibe similarity.
3. **Zero-Code Data Refresh (`NFR6`):** Replacing `data/movie_buddy_starter_3000.xlsx` and re-running the offline ingestion script atomically swaps the SQLite database, vector index, and manifest without modifying application code.
4. **Free, Local-First Execution:** Uses local Python tooling, SQLite, and the open-source `BAAI/bge-small-en-v1.5` embedding model (no paid APIs or external scraping required).

---

## 2. Offline Ingestion Pipeline

The offline ingestion pipeline runs whenever a new workbook snapshot is delivered (monthly refresh cadence per `Sources and credits`). It transforms the raw Excel sheets into validated relational tables, normalized lookup columns, and precomputed dense vectors.

```mermaid
flowchart TD
    A["Load Workbook<br/>data/movie_buddy_starter_3000.xlsx"] --> B["Parse Sheets<br/>Titles (3,000) &<br/>Where to watch (8,886)"]
    B --> C["Schema & Integrity Checks<br/>Verify required columns,<br/>unique title_id, region='IN',<br/>has_plot=1, join coverage"]
    C -->|"Validation fails"| ERR["Abort Ingestion<br/>Keep previous live artifacts"]
    C -->|"Validation passes"| D["Normalize Fields<br/>Booleans (0/1), numeric types,<br/>trimmed multi-value tags,<br/>empty certification_in → Unknown"]
    D --> E["Build Lookup & Filter Indexes<br/>Lowercase language/industry,<br/>access_type & platform_group,<br/>content_notes flags"]
    D --> F["Compute Embeddings<br/>Input: Titles.search_text<br/>Model: BAAI/bge-small-en-v1.5<br/>Normalize to unit L2 vectors"]
    E --> G["Write Staging Artifacts<br/>catalog.db.tmp +<br/>embeddings.npy.tmp +<br/>manifest.json.tmp"]
    F --> G
    G --> H["Post-Build Smoke Check<br/>Row counts = 3,000 / 8,886<br/>Vector shape = (3000, 384)"]
    H --> I["Atomic Swap to Live Store<br/>catalog.db + embeddings.npy<br/>+ manifest.json"]
```

### 2.1 Ingestion Stages

| Stage | Inputs | Actions & Rules | Outputs |
| :--- | :--- | :--- | :--- |
| **1. Sheet Extraction** | `Titles`, `Where to watch`, `Sources and credits` | Read workbook without modifying source file; extract all 39 `Titles` columns and 7 `Where to watch` columns. | In-memory tables |
| **2. Validation & Integrity** | Parsed tables | Verify `title_id` uniqueness (`m_*` / `tv_*`); confirm 100% of `Titles` join to `Where to watch`; enforce `region == 'IN'`; flag any row with `has_plot == 0`; verify `data_as_of` / `as_of` dates are present. | Validation report |
| **3. Normalization & Guardrails** | `Titles` & `Where to watch` | Convert `free_to_watch` and `has_plot` (`0`/`1` or `FALSE`/`TRUE`) to booleans; parse `release_year`, `runtime_min`, `seasons`, `episodes`, `binge_hours`, `rating`, `vote_count`, `popularity`; keep empty `certification_in` (1,226 rows) explicitly as `Unknown` (never safe or unsafe); trim whitespace (e.g., `'UA '`); split comma-separated `mood`, `themes`, `genres`, `watch_with`, `content_notes` into normalized tokens/junction tables. | Normalized records |
| **4. Embedding Generation** | `Titles.search_text` | Encode all 3,000 `search_text` strings using `BAAI/bge-small-en-v1.5` in batches; store float32 L2-normalized vectors aligned by row index to `title_id`. | `embeddings.npy` + `title_ids.json` |
| **5. Relational Storage & Indexing** | Normalized tables | Create SQLite tables `titles` and `where_to_watch` plus indexes on `title_id`, `type`, `language`, `release_year`, `runtime_min`, `free_to_watch`, `platform_group`, and `access_type`. | `catalog.db` |
| **6. Manifest & Atomic Swap** | Build metadata | Record `data_as_of` (`2026-11-21`), row counts, distinct languages/platforms/moods/themes, and embedding model name; atomically replace live store files so online readers never see half-written state. | `manifest.json` |

### 2.2 Storage Schema

```mermaid
flowchart LR
    subgraph sg_sqlite["catalog.db (SQLite)"]
        T["titles<br/>PK: title_id (TEXT)<br/>type, title, original_title<br/>language, industry, origin_country<br/>release_year, era, runtime_min, length_bucket<br/>seasons, episodes, binge_hours, status<br/>certification_in, genres, keywords<br/>mood, themes, intensity, watch_with, content_notes<br/>hook, overview, director_or_creator, top_cast<br/>rating, vote_count, popularity<br/>streaming_in, free_to_watch, watch_page_url<br/>poster_url, tmdb_url, imdb_url<br/>has_plot, search_text, data_as_of"]
        W["where_to_watch<br/>FK: title_id → titles.title_id<br/>title, platform, platform_group<br/>access_type, region ('IN'), as_of"]
        T -->|"1 : N via title_id"| W
    end

    subgraph sg_vec["Vector & Metadata Files"]
        V["embeddings.npy<br/>Row i ↔ title_ids[i]<br/>Float32 shape (3000, 384)"]
        M["manifest.json<br/>snapshot_date, counts,<br/>allowed filter vocabularies"]
    end

    T -.->|"Aligned by row index"| V
```

---

## 3. Online Retrieval Pipeline

The online pipeline handles each user request interactively (`NFR4`). It separates **structured constraint extraction** from **semantic vibe matching** and enforces a strict grounding & guardrail contract before returning up to 5 titles (`FR5`).

```mermaid
flowchart TD
    U["User Free-Text Query<br/>e.g. 'Something light about friendship,<br/>Kannada or Hindi, under 2 hours, free'"] --> P["1. Query Understanding<br/>Extract hard filters + vibe text"]

    P --> P_HARD["Hard Constraints<br/>languages: [Kannada, Hindi]<br/>type: Movie / Series / Any<br/>max_runtime_min: 120<br/>access: Free / Free with ads<br/>platform, era, min_rating, safety"]
    P --> P_VIBE["Semantic Vibe Query<br/>'light story about friendship'<br/>+ inferred mood/theme hints"]

    P_HARD --> SQL["2. Deterministic SQLite Filter<br/>Query titles JOIN where_to_watch<br/>WHERE region = 'IN'"]
    SQL --> GUARD["3. Apply Guardrails<br/>Treat empty certification_in as Unknown<br/>Exclude heavy/adult content_notes<br/>if family/light/kid-safe requested"]

    GUARD --> CHK{"4. Any matching<br/>candidates?"}

    CHK -->|"No (0 matches)"| RELAX["5a. Relaxation Analyzer<br/>Test dropping 1 constraint at a time<br/>(language / cost / runtime / format)<br/>Return clear message + relax tips"]

    CHK -->|"Yes (1 or more)"| ENC["5b. Encode Vibe Query<br/>BAAI/bge-small-en-v1.5<br/>(with BGE query prefix)"]
    ENC --> SIM["6. Hybrid Scoring<br/>Cosine similarity on candidate slice<br/>+ mood/theme/intensity match boost<br/>+ rating & vote_count tie-breaker"]
    SIM --> TOPK["7. Select Top ≤ 5 Titles<br/>Keep only genuine vibe matches"]
    TOPK --> ASSEM["8. Grounded Card Assembler<br/>Hydrate exact fields from SQLite<br/>Join all IN Where to watch rows<br/>Attach as_of date & 'Why it matches'"]
    ASSEM --> OUT["9. Render Response<br/>Up to 5 cards (mobile & desktop)<br/>or few-match relaxation note"]
```

### 3.1 Step-by-Step Retrieval Behavior

#### Step 1: Query Understanding (`FR2`, `FR10`)
- **Rule-first + lightweight parser:** Extracts explicit constraints from plain text using curated vocabularies from `manifest.json` (plus synonyms such as `"Sandalwood"` -> `Kannada`, `"Bollywood"` -> `Hindi`, `"under 2 hours"` -> `runtime_min <= 120`, `"free"` -> `Free` or `Free with ads`).
- **Multi-language OR semantics:** Multiple requested languages (`"Kannada or Hindi"`) map to `language IN ('Kannada', 'Hindi')`.
- **Length semantics across formats:**
  - For **Movies**, `"under N hours"` filters `runtime_min <= N * 60` (excluding rows with missing `runtime_min` when a strict limit is given).
  - For **Series**, checks `seasons` / `episodes` limits when stated, or `binge_hours` / `runtime_min` (episode length) when time-based limits are given, noting that 285 series have empty `runtime_min` and `binge_hours`.
- **Remaining vibe phrase:** Strips rigid filter boilerplate or preserves the full mood/theme expression as the semantic query string for embedding similarity.

#### Step 2 & 3: Hard Filtering & Guardrails (`FR3`, `FR7`, `NFR3`)
- **India Availability Join:** Always filters `Where to watch` with `region = 'IN'`.
  - `"free"` / `"free to watch"` requires `access_type IN ('Free', 'Free with ads')` (equivalently `Titles.free_to_watch = 1`).
  - Specific platform queries match against `platform_group` or `platform` (e.g., `Netflix`, `Amazon Prime Video`, `JioHotstar`, `ZEE5`, `SonyLIV`, `aha`, `Sun NXT`, `YouTube`).
  - `Rent`, `Buy`, and paid add-on channels (`Prime Video add on`, `Apple TV add on`) are evaluated from `where_to_watch` rather than `Titles.streaming_in` alone.
- **Safety & Certification Guardrails:**
  - Empty `certification_in` (`1,226` rows) is treated strictly as `Unknown`—never inferred as `U` (family-safe) or `A`.
  - When a query asks for `Light` intensity, `Family` (`watch_with`), or kid-friendly content, titles carrying `Adults only (A)` or severe `content_notes` (`Gore`, `Sexual content`, `Suicide or self harm`, etc.) are filtered out or penalized according to strictness.

#### Step 4 & 5a: Zero-Match & Sparse-Match Relaxation (`FR5`, `FR9`)
When strict filters produce `0` candidates (or fewer than requested):
- Run lightweight **counterfactual count queries** relaxing one constraint at a time:
  1. Allow `Subscription` or `Rent` alongside `Free`.
  2. Expand `runtime_min` ceiling (e.g., `+30 min`).
  3. Broaden `language` (e.g., include Hindi/English or related industry).
  4. Relax `type` (`Movie` vs. `Series`).
- Report clearly that no exact match exists in the dataset and present only **verified** relaxations that actually yield `> 0` titles.

#### Step 5b & 6: Semantic Vibe Search & Hybrid Ranking (`FR4`)
- Encode the vibe query once with `BAAI/bge-small-en-v1.5` (384 dimensions, L2-normalized).
- Slice `embeddings.npy` to only the candidate row indices surviving Steps 2–3, and compute dot-product cosine similarity in milliseconds (`NFR4`).
- Combine signals into a transparent final score:
  - **Primary weight:** Semantic cosine similarity (`search_text` embedding vs. query embedding).
  - **Metadata alignment boost:** Exact overlap with `mood`, `themes`, `intensity` (`Light` / `Medium` / `Heavy`), and `watch_with` (`Alone` / `Friends` / `Family` / `Date`).
  - **Quality & confidence tie-breaker:** Modest boost from `rating` weighted by `vote_count` (or `popularity` when the user asks for *"trending"* vs. *"hidden gems"* where lower `popularity` + high `rating` is preferred).
- Enforce a minimum vibe-relevance threshold so weakly related titles are omitted rather than padding to 5 (`FR5`).

#### Step 7 & 8: Grounded Card Assembly & Explanation (`FR6`, `FR8`, `NFR1`, `NFR2`)
- Hydrate up to 5 winning `title_id`s directly from `titles` and all matching `where_to_watch` rows (`region = 'IN'`).
- Populate every mandatory output field:
  - `Title`, `Type`, `Year` (`release_year`), `Language`, `Runtime / Seasons`, `Rating`, `Hook`, `Where to watch` (each legal India `platform` + `access_type`), and `Availability checked` (`as_of` / `data_as_of`).
- Generate **Why it matches** strictly from the intersection of parsed user constraints and the row's stored attributes (`mood`, `themes`, `genres`, `intensity`, `language`, `runtime_min`/`seasons`, and qualifying `access_type`).

---

## 4. End-to-End Request Sequence Flow

```mermaid
flowchart LR
    U["User UI<br/>Mobile / Desktop"] -->|"1. Send natural-language<br/>request"| API["Retriever Service<br/>Online Endpoint"]
    API -->|"2. Parse constraints<br/>& vibe text"| PARSER["Query Parser<br/>+ manifest.json"]
    PARSER -->|"3. Execute SQL<br/>hard filters"| DB[("SQLite<br/>catalog.db")]
    DB -->|"4. Return candidate<br/>title_ids + metadata"| API
    API -->|"5. Score candidate<br/>vectors"| VEC[("Vector Index<br/>embeddings.npy")]
    VEC -->|"6. Ranked top ≤ 5<br/>title_ids"| API
    API -->|"7. Fetch full rows +<br/>where_to_watch (IN)"| DB
    API -->|"8. Return grounded cards<br/>with as_of date"| U
```

---

## 5. Requirements Traceability Matrix

| Requirement | Architectural Mechanism |
| :--- | :--- |
| **FR1 — Dataset only** | Single SQLite + NumPy vector index built solely from `movie_buddy_starter_3000.xlsx`; no external title lookup. |
| **FR2 — Understand request** | Query parser extracts vibe phrase, languages, format, runtime/season limits, access/platform, era, and safety hints. |
| **FR3 — Hard filters** | Deterministic SQL `WHERE` clauses on `titles` and `where_to_watch` before semantic ranking. |
| **FR4 — Vibe matching** | Dense cosine similarity via `BAAI/bge-small-en-v1.5` over `Titles.search_text`, boosted by `mood`, `themes`, and `intensity`. |
| **FR5 — Result size (<= 5)** | Top-K cap at 5 with relevance floor so poor matches are omitted. |
| **FR6 — Full details** | Card assembler hydrates all 10 required fields directly from SQLite. |
| **FR7 — Legal IN streaming** | `where_to_watch` scoped to `region = 'IN'` showing `platform`, `access_type`, and `as_of`. |
| **FR8 — Explain the match** | Template/grounded reason builder referencing only matched query terms and stored title attributes. |
| **FR9 — No/few matches** | Counterfactual single-constraint relaxation checks against SQLite returning verified relaxation tips. |
| **FR10 — Multilingual** | All 10 dataset languages (`Kannada`, `Hindi`, `Tamil`, `Telugu`, `Malayalam`, `English`, `Korean`, `Japanese`, `Spanish`, `French`) + industry aliases indexed. |
| **NFR1 — Accuracy** | Display fields read verbatim from `catalog.db`; no LLM rewriting of facts. |
| **NFR2 — Transparency** | `as_of` / `data_as_of` (`2026-11-21`) always displayed on every recommendation card. |
| **NFR3 — Legality** | Only JustWatch-via-TMDB `where_to_watch` entries and `watch_page_url` / `tmdb_url` / `imdb_url` are surfaced; zero piracy references. |
| **NFR4 — Speed** | Precomputed 3,000 x 384 float32 embeddings + indexed SQLite queries execute in tens of milliseconds locally. |
| **NFR5 — Usability** | Concise structured card payload optimized for mobile and desktop scanning. |
| **NFR6 — Maintainable** | Offline ingestion script refreshes `catalog.db`, `embeddings.npy`, and `manifest.json` atomically with no code changes. |
