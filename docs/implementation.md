# Movie Buddy — Implementation Plan

- **Document Date:** 2026-12-07
- **Source Architecture:** [architecture.md](file:///c:/Users/Sukhi%20R%20Rao/Desktop/Movie%20Buddy/docs/architecture.md)
- **Problem Statement & Dataset Context:** [problemStatement.md](file:///c:/Users/Sukhi%20R%20Rao/Desktop/Movie%20Buddy/docs/problemStatement.md)
- **Dataset Snapshot:** [movie_buddy_starter_3000.xlsx](file:///c:/Users/Sukhi%20R%20Rao/Desktop/Movie%20Buddy/data/movie_buddy_starter_3000.xlsx) (`3,000` `Titles`, `8,886` `Where to watch` rows, `as_of = 2026-11-21`)

---

## Free Tools, Models & Platform Limits Budget

Every component is selected to stay **100% free** and fit within free-tier quotas:

| Layer | Free Choice | License / Cost | Key Limits & Design Implication |
| :--- | :--- | :--- | :--- |
| **Language & Web API** | Python 3.11+ & FastAPI + Uvicorn | Open source (MIT) | Lightweight async HTTP server (~40–60 MB base RAM) |
| **Relational Store** | SQLite (`sqlite3`, stdlib) | Public domain | Zero cost, zero external server, no 30-day free-DB expiry |
| **Chunking / Tokenizer** | `transformers` / `tokenizers` (offline) | Apache 2.0 | Runs offline only; not needed in Render runtime container |
| **Embedding Model** | `BAAI/bge-small-en-v1.5` | MIT licence | 384-d vectors, 512-token window; precompute all 3,000 offline |
| **Vector Store & Query Encoder** | **`ChromaDB`** (`PersistentClient` at `data/chroma`) + **`fastembed`** (`BAAI/bge-small-en-v1.5` ONNX Runtime) | Apache 2.0 / MIT | Avoids PyTorch; pass precomputed `fastembed` vectors explicitly so Chroma never downloads a second model; keep telemetry disabled and RAM lean for Render's 512 MB cap |
| **LLM Generation** | Groq API Free Tier (`openai/gpt-oss-20b`, `temperature=0.2`, `max_tokens=500`) | Free tier | Remote LPU inference uses **0 MB** local model RAM (safe for Render's 512 MB cap). Org-level limits (~30 RPM, ~1,000 RPD, ~8K TPM, ~200K TPD); compact prompts + deterministic fallback |
| **Frontend UI** | Jinja2 / static HTML + CSS + vanilla JS (or HTMX) served by FastAPI | Open source | Zero build-server overhead; < 50 KB page payload saves Render's 5 GB/month bandwidth |
| **Testing** | `pytest` + FastAPI `TestClient` | MIT | Local & CI tests with mocked Groq responses (0 API quota spent) |
| **Hosting** | Render Free Web Service | Free tier | **512 MB RAM**, **0.1 CPU**, **750 hrs/month**, **5 GB/month bandwidth**, **15-min idle spin-down** (~50–60s cold start), **ephemeral disk** (bundle `catalog.db` & `embeddings.npy` in repo/build) |

```mermaid
flowchart LR
    P0["Phase 0<br/>Setup"] --> P1["Phase 1<br/>Load & Clean"]
    P1 --> P2["Phase 2<br/>Chunking"]
    P2 --> P3["Phase 3<br/>Embeddings & Vector DB"]
    P3 --> P4["Phase 4<br/>Retrieval"]
    P4 --> P5["Phase 5<br/>Groq Generation"]
    P5 --> P6["Phase 6<br/>Guardrails"]
    P6 --> P7["Phase 7<br/>UI"]
    P7 --> P8["Phase 8<br/>Testing"]
    P8 --> P9["Phase 9<br/>Deploy on Render"]
```

---

## Phase 0: Setup

- **Goal:** Establish a clean, reproducible local repository structure and Python environment pinned to free, lightweight dependencies with clear separation between offline ingestion and online serving.
- **Task:**
  1. Initialize project layout:
     - `ingest/` (offline Excel-to-SQLite + embedding pipeline)
     - `app/` (FastAPI service, retrieval, Groq client, guardrails, UI templates/static)
     - `artifacts/` (generated `catalog.db`, `embeddings.npy`, `title_ids.json`, `manifest.json`)
     - `tests/` (`pytest` suite)
  2. Create separate dependency files:
     - `requirements.txt` (minimal runtime only: `fastapi`, `uvicorn`, `numpy`, `fastembed`, `chromadb`, `groq`, `jinja2`, `python-dotenv`)
     - `requirements-dev.txt` (offline ingestion + testing: `openpyxl`, `pytest`, `httpx`, `tokenizers`)
  3. Add `.env.example` (`GROQ_API_KEY`, `GROQ_MODEL`, `ARTIFACTS_DIR`) and `.gitignore` (ignore `.env`, `__pycache__/`, `.venv/`).
  4. Configure local logging and startup config validation without committing secrets.
- **Exit Criteria:**
  - Virtual environment installs `requirements.txt` and `requirements-dev.txt` cleanly with zero paid dependencies.
  - Directory skeleton exists and `uvicorn app.main:app` boots a `/health` endpoint returning `200 OK`.
  - `.env` is excluded from Git and `.env.example` documents all required environment variables.

---

## Phase 1: Load and Clean the Data

- **Goal:** Ingest `data/movie_buddy_starter_3000.xlsx` deterministically into a validated, normalized SQLite database (`artifacts/catalog.db`) that serves as the single source of truth (`FR1`, `NFR1`, `NFR6`).
- **Task:**
  1. Parse `Titles` (`3,000` rows, `39` columns), `Where to watch` (`8,886` rows, `7` columns), and `Sources and credits` using `openpyxl` (`read_only=True`, `data_only=True`).
  2. Enforce integrity assertions before writing:
     - Exact required columns present; `title_id` unique (`m_*` / `tv_*`).
     - Every `Titles` row has `has_plot` truthy (`1`/`TRUE`) and at least one matching row in `Where to watch`.
     - Every `Where to watch` row has `region == 'IN'` and valid `as_of` date (`2026-11-21`).
  3. Clean and normalize fields:
     - Trim trailing whitespace (e.g., `certification_in` `'UA '` → `'UA'`).
     - Convert empty `certification_in` (`1,226` rows) explicitly to `'Unknown'` (never treat as safe or unsafe).
     - Cast `release_year`, `seasons`, `episodes` to integers where present; `runtime_min`, `binge_hours`, `rating`, `vote_count`, `popularity` to floats/ints; `free_to_watch` and `has_plot` (`0`/`1`) to booleans.
     - Preserve `NULL` for missing `runtime_min`/`length_bucket` (`285` series) and `binge_hours` (`2,749` rows).
     - Normalize comma-separated multi-value fields (`mood`, `themes`, `genres`, `watch_with`, `content_notes`) into canonical trimmed lists/lookup columns.
  4. Write `titles` and `where_to_watch` tables plus SQLite B-tree indexes (`title_id`, `type`, `language`, `release_year`, `runtime_min`, `free_to_watch`, `platform_group`, `access_type`) into staging `.tmp` files and atomically swap to `artifacts/catalog.db`.
  5. Emit `artifacts/manifest.json` with `data_as_of`, row counts, and distinct filter vocabularies.
- **Exit Criteria:**
  - `artifacts/catalog.db` builds cleanly from `data/movie_buddy_starter_3000.xlsx` via a single CLI command (`python -m ingest.build`).
  - SQLite queries confirm `3,000` rows in `titles` (`2,477` Movies, `523` Series), `8,886` rows in `where_to_watch` (`region = 'IN'`), `0` orphan `title_id`s, and `1,226` `certification_in = 'Unknown'` rows.
  - Re-running ingestion is idempotent and leaves live artifacts untouched if validation fails.

---

## Phase 2: Chunking

- **Goal:** Prepare **1 enriched atomic semantic chunk per title (`1 title = 1 chunk`)** aligned to `title_id`, closing metadata omissions in raw `search_text` while staying safely within `BAAI/bge-small-en-v1.5`'s `512`-token context window (`EC-CHK-01`–`EC-CHK-04`).
- **Chosen Strategy — Entity-Level Enriched Chunking + Token-Overflow Guard:**
  - Data audit on `data/processed/titles.jsonl` shows raw `search_text` is `77`–`1,103` chars (`10`–`184` words, avg `65.3` words), so all `3,000` titles fit inside a single `512`-token window. However, `search_text` omits `mood` on `2,883/3,000` rows, `themes` on `1,091/1,714` themed rows, `top_cast` on `2,923/2,985`, `director_or_creator` on `2,877/2,908`, and `intensity` / `watch_with` / `industry`.
  - Rather than splitting short title records into fixed-size slices or separate multi-aspect vectors, each `title_id` produces **1 holistic chunk** combining `search_text` with those missing semantic/discovery fields, while `where_to_watch` and numeric constraints remain in SQLite for deterministic pre-filtering (`FR3`, `FR7`).
- **Task:**
  1. **Build Enriched Chunk Text (`ingest/chunker.py`):**
     - Start from `Titles.search_text` and append a compact footer containing only non-empty fields not already present: `Original title` (when different from `title`), `Industry`, `Mood`, `Themes`, `Intensity`, `Watch with`, `Director/Creator`, and `Cast`.
     - Exclude streaming availability (`where_to_watch`), `rating`, `runtime_min`, and `certification_in` from embedding text so hard filters remain deterministic in SQL.
  2. **Enforce Token-Budget & Overflow Policy:**
     - Count tokens using the `BAAI/bge-small-en-v1.5` tokenizer (`tokenizers`) with a conservative `480`-token target (`512` hard max).
     - If `token_count <= 480`: emit 1 atomic chunk (`chunk_id = "{title_id}#0"`).
     - If a future dataset refresh (`NFR6`) adds a synopsis exceeding `480` tokens: split on sentence boundaries (falling back to word windows for oversized periodless text) with `64`-token overlap, prefixing every chunk with `"{title} ({release_year}). {language} {type}."`, and aggregate scores via max-pooling per `title_id` at retrieval time.
  3. **Persist Chunks & Mapping:**
     - Save all chunks atomically to `data/processed/chunks.jsonl` (`chunk_id`, `title_id`, `chunk_index`, `token_count`, `text`, plus filter metadata reference) and `artifacts/chunk_map.json` / `artifacts/title_ids.json`.
- **Exit Criteria:**
  - `python -m ingest.chunker` writes `data/processed/chunks.jsonl` (`3,000` chunks for the starter dataset) and `artifacts/chunk_map.json`.
  - Token-length audit logs min, average, p95, and max token counts across all chunks and confirms `0` chunks exceed `512` tokens.
  - Unit tests pass for standard single-chunk enrichment, synthetic `> 480`-token sentence splitting, periodless word-window splitting, and `title_id` max-pooling deduplication.

---

## Phase 3: Embeddings and Vector Database

- **Goal:** Generate dense 384-dimensional embeddings for all `3,000` enriched chunks offline using `fastembed` (`BAAI/bge-small-en-v1.5`, MIT licence, local CPU/ONNX, zero PyTorch, zero API keys) and persist every vector, document, and metadata record in **ChromaDB** inside `data/chroma/`.
- **Task:**
  1. **Offline Embedding & ChromaDB Persistence (`ingest/embed.py`):**
     - Load `BAAI/bge-small-en-v1.5` via `fastembed` (`TextEmbedding`, CPU ONNX Runtime—no PyTorch).
     - Batch-encode all `3,000` enriched chunks from `data/processed/chunks.jsonl` (`batch_size=64`), L2-normalized (`float32`, `384-d`).
     - Initialize `chromadb.PersistentClient(path="data/chroma")` with anonymized telemetry disabled and open collection `movie_buddy_titles` (`hnsw:space = "cosine"`).
     - Store every chunk (`ids = chunk_id`, `embeddings`, `documents = text`, and clean scalar/filterable `metadatas` joined from `data/processed/titles.jsonl` and `where_to_watch.jsonl`: `title_id`, `type`, `title`, `language`, `industry`, `release_year`, `era`, `runtime_min`, `seasons`, `episodes`, `certification_in`, `intensity`, `mood`, `themes`, `genres`, `watch_with`, `content_notes`, `free_to_watch`, `platforms`, `access_types`, `rating`, `vote_count`, `popularity`, `data_as_of`). Pass `embedding_function=None` so ChromaDB uses our precomputed `fastembed` vectors directly without downloading Chroma's default model.
     - Also export `artifacts/embeddings.npy` (`(3000, 384)` `float32`) and `artifacts/title_ids.json` as lightweight parity/backup artifacts.
  2. **Online Query Embedding & ChromaDB Reader (`app/embeddings.py`):**
     - Encode only the incoming user vibe query using `fastembed` (`BAAI/bge-small-en-v1.5`) with the BGE retrieval query prefix (`"Represent this sentence for searching relevant passages: "`), L2-normalized.
     - Query `data/chroma` (`movie_buddy_titles`) using candidate `title_id` filter (`where={"title_id": {"$in": candidate_ids}}`) or metadata filters (`embedding_function=None`).
  3. **Parity & Render-Tier Check:**
     - Verify `collection.count() == 3000`, zero `NaN`/`Inf`, L2 norm ≈ `1.0`, and confirm memory stays lean (`--workers 1`, telemetry off).
- **Exit Criteria:**
  - `data/chroma/` persists ChromaDB collection `movie_buddy_titles` with exact `count() == 3000` and full chunk documents + metadata.
  - Every embedding vector has `384` dimensions, L2 norm ≈ `1.0` (`±1e-5`), and zero `NaN`/`Inf` values.
  - Sample semantic sanity queries (e.g., *"light story about friendship"*, *"dark Korean thriller"*) return expected titles in top 10 before filtering.

---

## Phase 4: Retrieval

- **Goal:** Build a deterministic-filter + semantic-rank retrieval engine using SQLite (`artifacts/catalog.db`), `fastembed` (`BAAI/bge-small-en-v1.5`), and ChromaDB (`data/chroma/`) that parses natural-language queries, enforces all explicit constraints on India availability, ranks matches by hybrid vibe + metadata + quality score, and proposes verified relaxations when zero matches exist (`FR2`–`FR5`, `FR7`, `FR9`, `FR10`, `NFR4`).
- **Task:**
  1. **Query Parser (`app/parser.py`):**
     - Extract structured constraints deterministically using `manifest.json` vocabularies + synonym rules:
       - `languages`: e.g. `"Kannada or Hindi"` → `['Kannada', 'Hindi']` (`OR` semantics), plus industry aliases (`Sandalwood` → `Kannada`, `Bollywood` → `Hindi`, `Kollywood` → `Tamil`, `Tollywood` → `Telugu`, `Mollywood` → `Malayalam`, `K-drama` → `Korean` + `Series`).
       - `type`: `Movie` / `Series` / `None`.
       - `max_runtime_min` / `max_seasons` / `max_episodes` / `max_binge_hours`: e.g. `"under 2 hours"` → `120` min, `"90 mins"` → `90`, `"1.5 hrs"` → `90`.
       - `access_types` & `platforms`: `"free"` / `"free to watch"` → `['Free', 'Free with ads']`; platform names → `platform_group` (`Netflix`, `Amazon Prime Video`, `JioHotstar`, `ZEE5`, `SonyLIV`, `aha`, `Sun NXT`, `YouTube`, `Apple TV`, etc.).
       - `era` / `min_year` / `max_year` / `min_rating` / `watch_with` / `intensity` / `moods` / `themes` / `safety_mode` (kid-safe / family-friendly) / `popularity_bias` (`"hidden_gem"` vs. `"popular"`).
       - Negations (`EC-PRS-07`): `excluded_genres`, `excluded_platforms`, `excluded_content_notes` (e.g., `"no horror"`, `"no gore"`, `"exclude Netflix"`).
     - Preserve the remaining mood/theme expression as `vibe_query`.
  2. **Hard Filter Gate (`app/catalog.py`):**
     - Query `artifacts/catalog.db` (`titles` joined via `EXISTS` on `where_to_watch` where `region = 'IN'`) so `1:N` watch rows never duplicate candidate `title_id`s (`EC-FLT-10`).
     - Enforce `OR` across multiple requested languages and `AND` across distinct constraint categories.
     - Exclude `runtime_min IS NULL` when a strict `max_runtime_min` is given (`EC-FLT-01`).
     - Treat `certification_in = 'Unknown'` strictly as unknown (never safe/unsafe) and block `Adults only (A)` / severe `content_notes` when family/kid-safe/light cues are requested (`EC-GRD-03`, `EC-GRD-04`, `EC-GRD-05`).
  3. **Hybrid Vibe Scorer (`app/retriever.py`):**
     - Encode `vibe_query` with `fastembed` (`BAAI/bge-small-en-v1.5`) and query ChromaDB (`data/chroma/` `movie_buddy_titles`) constrained to surviving candidate `title_id`s (`where={"title_id": {"$in": candidate_ids}}` when filtered, or full collection when unconstrained), max-pooling by `title_id` (`EC-CHK-04`).
     - Compute transparent hybrid score:
       - `semantic_score = 1.0 - cosine_distance` (primary signal; `0.0` if query has no vibe text)
       - `metadata_boost`: bounded bonus (`<= 0.20`) for exact `mood`, `themes`, `intensity`, `watch_with`, and `genres` alignment
       - `quality_tiebreaker`: bounded bonus (`<= 0.08`) from `rating` + `log1p(vote_count)` (or inverted `popularity` for `"hidden gems"` queries, handling `rating IS NULL` safely)
     - Cap at **up to 5 titles** (`FR5`) above a minimum semantic relevance floor when `vibe_query` is present, and hydrate full card fields + all India `where_to_watch` rows + `as_of` date from SQLite.
  4. **Relaxation Analyzer (`FR9`):**
     - If `0` candidates survive hard filters, run counterfactual SQL count queries relaxing one constraint at a time (access type, runtime ceiling +30 min, language list, format) and return only verified options with `count > 0`.
- **Exit Criteria:**
  - For the reference query *"Something light about friendship, Kannada or Hindi, under 2 hours, free to watch"*, 100% of returned titles are Kannada or Hindi, `runtime_min ≤ 120`, and have at least one India `Free` or `Free with ads` option in `where_to_watch`.
  - Impossible constraint combinations return `0` fabricated titles plus accurate counterfactual relaxation counts.
  - 3 diverse test queries run end-to-end returning top-5 ranked results with exact hybrid/semantic scores and grounded India watch options.

---

## Phase 5: Generation with Groq

- **Goal:** Use Groq's free-tier LLM API (`openai/gpt-oss-20b`, `temperature = 0.2`, `max_tokens = 500`) exclusively for concise, grounded *"Why it matches"* explanations and zero-match relaxation phrasing—using **zero local model RAM** (Render 512 MB safe) while staying well inside Groq's free-tier TPM/RPD caps and providing a zero-cost deterministic fallback (`FR8`).
- **Task:**
  1. **System Prompt & Grounded Contract (`app/prompts.py`):**
     - Define `SYSTEM_PROMPT` enforcing: recommend **only** titles returned in `candidates` by the retriever; never invent or alter factual metadata; when `candidates` is empty, clearly state nothing matches and present only verified `relaxations`; never mention pirated or non-India sources; output strict JSON (`status`, `summary`, optional `relaxation_advice`, `recommendations`).
  2. **Client & Free-Tier Budget Configuration (`app/llm_groq.py`):**
     - Use official `groq` Python SDK with `GROQ_API_KEY` and `GROQ_MODEL` defaulting to `openai/gpt-oss-20b`.
     - Set `timeout = 8.0` s, `temperature = 0.2`, `max_tokens = 500`, and `response_format={"type": "json_object"}`.
  3. **Token-Diet Prompting (Respecting ~8K TPM Free Cap):**
     - Send **only** the `≤ 5` already-filtered and ranked candidate records with compact fields (`title_id`, `title`, `language`, `type`, `runtime_min`/`seasons`, `mood`, `themes`, `genres`, `intensity`, `hook`, top qualifying India `where_to_watch` entries), keeping input size `< 900` tokens (`< 1,400` total tokens with `max_tokens = 500`).
  4. **Rate-Limit & Outage Resilience (`EC-LLM-01`–`EC-LLM-08`):**
     - Add a bounded in-memory LRU cache (`maxsize = 256`) keyed by `(normalized_query, tuple(title_ids))` so repeated queries consume `0` Groq tokens and minimal RAM.
     - On `429` rate limit, timeout, missing/placeholder API key, `model_not_found`, or JSON parse failure, seamlessly fall back to the deterministic grounded reason builder (`FR8`, `NFR4`).
- **Exit Criteria:**
  - `openai/gpt-oss-20b`, `temperature = 0.2`, and `max_tokens = 500` are configured and verified in `app/prompts.py` and `app/llm_groq.py`.
  - Mocked Groq tests verify valid JSON `why_it_matches` enrichment, zero-match (`no_match`) handling, LRU cache hits, and automatic deterministic fallback on `429`/timeout/malformed JSON/hallucinated `title_id` with zero HTTP 500 errors.

---

## Phase 6: Guardrails

- **Goal:** Enforce strict non-hallucination, safety, legality, and freshness invariants across **both** the user question (pre-retrieval) and the LLM answer (post-generation) using plain Python rules and `SYSTEM_PROMPT`—with zero extra libraries and zero paid guardrail services (`FR1`, `FR7`, `NFR1`–`NFR3`).
- **Task:**
  1. **Pre-Retrieval Input Guardrail (`validate_query` in `app/guardrails.py`):**
     - **Length & Empty Check:** Reject empty/whitespace queries and queries `> MAX_QUERY_CHARS` (`500` chars) with a helpful prompt hint (`EC-PRS-10`).
     - **Prompt-Injection Check:** Detect override phrases (`ignore previous instructions`, `system prompt`, `jailbreak`, `forget your rules`) and block before hitting retrieval or Groq (`EC-GRD-08`).
     - **Piracy Blocker (`NFR3`):** Detect torrent/pirate terms (`torrent`, `pirated`, `telegram link`, `tamilrockers`, `123movies`, `fmovies`, `magnet:`) and refuse politely, steering to legal India streaming (`EC-GRD-06`).
     - **Non-India Region Guardrail (`FR7`):** Detect explicit non-India platform requests (`US Netflix`, `Hulu`, `BBC iPlayer`, `HBO Max`) and explain Movie Buddy covers legal India streaming only (`EC-GRD-07`).
     - **Off-Topic Filter:** Catch clearly non-entertainment prompts (coding, math, finance) when no movie/series/vibe cues exist, returning usage examples without spending Groq tokens (`EC-GRD-09`).
  2. **Post-LLM Output Guardrail (`enforce_output_guardrails` in `app/guardrails.py`):**
     - **SQLite Grounding & Re-hydration (`FR1`, `NFR1`):** Verify every `title_id` exists in `catalog.db`, cap at `<= MAX_RESULTS` (`5`), and source all factual fields (`title`, `type`, `year`, `language`, `runtime_min`, `seasons`, `rating`, `hook`, `where_to_watch`, `as_of`) exclusively from SQLite.
     - **Contradiction & Piracy Scan (`EC-GRD-02`):** Inspect Groq `why_it_matches` text using plain regex/substring rules: reject if it contains piracy terms or cites a wrong runtime (e.g., `"95 min"` when `runtime_min == 135`), wrong language, or ungrounded platform; replace flagged text with deterministic grounded reason.
     - **Certification & Content-Notes Safety (`EC-GRD-03`–`EC-GRD-05`):** Treat `certification_in == 'Unknown'` strictly as unknown (never safe/`U`), and ensure `Adults only (A)` / severe `content_notes` never leak into `family_safe` or `strict_kids` outputs.
     - **India-Only & Freshness Enforcement (`NFR2`, `EC-GRD-10`):** Strip any non-`IN` watch entries and guarantee every card includes a non-empty `as_of` date (`2026-11-21`).
  3. **End-to-End Guarded Orchestrator (`run_guarded_recommendation`):**
     - Chain `validate_query` → `MovieBuddyRetriever.retrieve` → `GroqRecommender.generate` → `enforce_output_guardrails`.
- **Exit Criteria:**
  - Automated guardrail tests (`tests/test_phase6_guardrails.py`) verify: `0` ungrounded `title_id`s, `0` piracy/non-India links, `100%` presence of `as_of` date, `Unknown` certification never treated as `U`, prompt-injection/off-topic blocking before retrieval, and automatic fallback when mocked Groq output injects fake titles or contradictory runtimes/platforms.

---

## Phase 7: UI

- **Goal:** Connect the Google Stitch cinematic single-page UI (`UI/index.html`) directly to Movie Buddy's Phase 6 guarded recommendation pipeline via a lightweight FastAPI server ready for Render's free tier (`NFR5`).
- **Task:**
  1. **Serve Static Single-Page UI (`app/main.py` + `UI/index.html`):**
     - Preserve the exact Google Stitch design in `UI/index.html` (dark cinematic palette, responsive mobile/desktop layout, quick-try chips, filter pills, 5-card grid, zero-match relaxation card, and TMDB/JustWatch footer).
     - Serve `UI/index.html` at `GET /` with `GZipMiddleware` enabled to stay well within Render's `5 GB/month` bandwidth cap.
  2. **Connect End-to-End API (`POST /api/recommend`):**
     - Initialize `MovieBuddyRetriever` (`catalog.db` + `data/chroma` + `fastembed`) and `GroqRecommender` once during FastAPI `lifespan` (`--workers 1`).
     - Accept `{ "query": "...", "filters": [...] }`, run `run_guarded_recommendation` (Phase 4 retrieval + Phase 5 Groq + Phase 6 pre/post guardrails), and return `status`, `summary`, `relaxation_advice`, `relaxations`, `recommendations`, and `generation_source`.
  3. **Wire Interactive Frontend Behavior (`UI/index.html` `<script>`):**
     - Replace mock `setTimeout` handlers with live `fetch('/api/recommend')` calls (using `AbortController` to prevent double-submit races).
     - Render Phase 6 grounded cards safely via `textContent` / DOM creation (XSS-safe), handling missing/broken posters (`onerror` SVG fallback), `NULL` series runtimes (`Seasons` / `Episodes`), color-coded `Where to watch in India` badges, and `Availability checked: YYYY-MM-DD` (`as_of`).
     - Wire zero-match and guardrail states to display `relaxations` as clickable one-tap chips that re-query `/api/recommend`.
- **Exit Criteria:**
  - `GET /` serves `UI/index.html` (`200 OK`, gzipped, `< 100 KB`).
  - Submitting a question or clicking an example chip calls `POST /api/recommend` and renders live Phase 6 grounded movie/series cards with all 10 required fields.
  - Zero-match and blocked-input queries display clear messages and working relaxation chips.

---

## Phase 8: Testing

- **Goal:** Verify end-to-end correctness, dataset grounding, constraint fidelity, guardrail enforcement, empty-state handling, and UI stability before deployment.
- **Task:**
  1. **Data & Ingestion Tests (`tests/test_ingest.py`):**
     - Validate `catalog.db` row counts (`3,000` / `8,886`), ChromaDB `data/chroma` `count() == 3000`, `384`-d vectors, zero NaNs, and 100% `title_id` alignment.
  2. **Parser & Hard-Filter Tests (`tests/test_retrieval.py`):**
     - Test multi-language `"X or Y"`, format (`Movie` vs. `Series`), runtime ceilings (`under 2 hours`), `free_to_watch`, platform filters (`Netflix`, `JioHotstar`, `YouTube`), and series missing `runtime_min` edge cases.
  3. **Guardrail & Groq Fallback Tests (`tests/test_guardrails.py`):**
     - Test empty `certification_in` → `Unknown`, `content_notes` exclusions, `as_of` presence, and mocked Groq failures (`429`, malformed JSON, hallucinated title injection).
  4. **End-to-End API & UI Smoke Tests (`tests/test_api.py`):**
     - Use FastAPI `TestClient` against real `catalog.db` + `embeddings.npy` across 10+ representative multilingual queries (Kannada, Hindi, Tamil, Telugu, Malayalam, English, Korean) and impossible zero-match queries (`FR9`).
  5. **Latency & Memory Benchmark:**
     - Measure warm query latency (`< 200 ms` excluding Groq network call) and peak RSS memory (`< 350 MB`) to confirm Render 512 MB safety margin.
- **Exit Criteria:**
  - `pytest` passes 100% of unit, integration, and guardrail tests with zero skipped assertions.
  - Benchmark confirms peak process RAM `< 350 MB` and `100%` of returned titles pass strict dataset-grounding checks.

---

## Phase 9: Deploy on Render

- **Goal:** Deploy Movie Buddy to Render's free Web Service tier reliably within its 512 MB RAM, 0.1 CPU, 5 GB/month bandwidth, ephemeral disk, and 15-minute spin-down constraints.
- **Task:**
  1. **Artifact Packaging for Stateless Container:**
     - Commit prebuilt `artifacts/catalog.db`, `data/chroma/`, `artifacts/title_ids.json`, and `artifacts/manifest.json`—or run `ingest` only in CI/locally, **not** during Render's runtime startup—so cold starts don't load `openpyxl` or re-embed 3,000 rows on 0.1 CPU.
  2. **Pre-warm ONNX Model in Build Step:**
     - Add `render.yaml` / Render Web Service config:
       - Build Command: `pip install -r requirements.txt && python -c "from fastembed import TextEmbedding; TextEmbedding('BAAI/bge-small-en-v1.5')"` (caches the small ONNX model into the image layer rather than downloading on every cold start).
       - Start Command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 1` (single worker keeps RAM well below 512 MB).
  3. **Configure Environment & Health Checks:**
     - Set `GROQ_API_KEY` and `GROQ_MODEL` in Render Dashboard Environment Variables (secret, never committed).
     - Set Health Check Path to `/health` (returns `200 OK` only after `catalog.db`, `data/chroma`, and `TextEmbedding` load cleanly).
  4. **Free-Tier Operational Tuning:**
     - Enable gzip compression middleware in FastAPI to stretch the 5 GB/month outbound bandwidth cap.
     - Surface a friendly UI loading indicator noting up to ~50–60s initial wake-up when Render spins up from idle.
  5. **Post-Deploy Verification:**
     - Smoke-test live Render HTTPS URL with mobile & desktop browsers using the example query, a zero-match query, and `/health`.
- **Exit Criteria:**
  - Live Render URL serves `/health` (`200 OK`) and handles end-to-end queries without exceeding 512 MB RAM (`OOMKilled` = 0).
  - All Section 4 card fields, `as_of` dates (`2026-11-21`), India streaming platforms, and TMDB/JustWatch attributions render properly on the live site.
  - Refreshing the dataset requires only replacing `data/movie_buddy_starter_3000.xlsx`, running `python -m ingest.build` locally, and pushing the updated `artifacts/` to trigger a Render redeploy (`NFR6`).
