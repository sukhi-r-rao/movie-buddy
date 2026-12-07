"""Phase 2 chunking: 1-title = 1 enriched atomic chunk with token-overflow guard."""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
from pathlib import Path
from typing import Any, Callable

from huggingface_hub import hf_hub_download
from tokenizers import Tokenizer

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_TITLES_JSONL = BASE_DIR / "data" / "processed" / "titles.jsonl"
DEFAULT_CHUNKS_JSONL = BASE_DIR / "data" / "processed" / "chunks.jsonl"
DEFAULT_CHUNK_MAP_JSON = BASE_DIR / "artifacts" / "chunk_map.json"
DEFAULT_MODEL_NAME = "BAAI/bge-small-en-v1.5"

MAX_CHUNK_TOKENS = 480
HARD_MODEL_LIMIT = 512
OVERLAP_TOKENS = 64

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


def load_bge_tokenizer(model_name: str = DEFAULT_MODEL_NAME) -> Tokenizer:
    """Load the BGE tokenizer from local cache first, falling back to Hub."""
    try:
        local_path = hf_hub_download(
            repo_id=model_name, filename="tokenizer.json", local_files_only=True
        )
        return Tokenizer.from_file(local_path)
    except Exception:
        return Tokenizer.from_pretrained(model_name)


def make_token_counter(tokenizer: Tokenizer) -> Callable[[str], int]:
    """Return a function counting exact BGE tokens (including special tokens)."""

    def _count(text: str) -> int:
        return len(tokenizer.encode(text).ids)

    return _count


def build_header_prefix(row: dict[str, Any]) -> str:
    """Build compact identity header prefixed onto overflow sub-chunks."""
    title = row.get("title") or "Untitled"
    year = row.get("release_year")
    year_str = f" ({year})" if year else ""
    language = row.get("language") or ""
    title_type = row.get("type") or ""
    descriptor = " ".join(part for part in (language, title_type) if part).strip()
    if descriptor:
        return f"{title}{year_str}. {descriptor}."
    return f"{title}{year_str}."


def build_enriched_chunk_text(row: dict[str, Any]) -> str:
    """Combine search_text with semantic discovery metadata omitted from raw text."""
    base_text = (row.get("search_text") or "").strip()
    lower_base = base_text.lower()

    clauses: list[str] = []

    orig_title = (row.get("original_title") or "").strip()
    title = (row.get("title") or "").strip()
    if orig_title and orig_title != title and orig_title.lower() not in lower_base:
        clauses.append(f"Original title: {orig_title}")

    industry = (row.get("industry") or "").strip()
    if industry and industry.lower() not in lower_base:
        clauses.append(f"Industry: {industry}")

    for label, field in (
        ("Mood", "mood"),
        ("Themes", "themes"),
        ("Intensity", "intensity"),
        ("Watch with", "watch_with"),
    ):
        val = (row.get(field) or "").strip()
        if val:
            clauses.append(f"{label}: {val}")

    director = (row.get("director_or_creator") or "").strip()
    if director and director.lower() not in lower_base:
        clauses.append(f"Director/Creator: {director}")

    top_cast = (row.get("top_cast") or "").strip()
    if top_cast and top_cast.lower() not in lower_base:
        clauses.append(f"Cast: {top_cast}")

    if not clauses:
        return base_text
    return f"{base_text}\nDetails: {'. '.join(clauses)}."


def _split_long_unit_by_words(
    unit: str,
    prefix: str,
    count_tokens: Callable[[str], int],
    max_tokens: int,
    overlap_tokens: int,
) -> list[str]:
    """Split a periodless oversized string into word windows fitting max_tokens."""
    words = unit.split()
    if not words:
        return [prefix]

    chunks: list[str] = []
    start = 0
    while start < len(words):
        end = start + 1
        best_end = end
        while end <= len(words):
            candidate = f"{prefix} {' '.join(words[start:end])}".strip()
            if count_tokens(candidate) <= max_tokens:
                best_end = end
                end += 1
            else:
                break

        chunk_text = f"{prefix} {' '.join(words[start:best_end])}".strip()
        chunks.append(chunk_text)
        if best_end >= len(words):
            break

        # Approximate overlap in words (~0.75 words/token) while guaranteeing progress
        overlap_words = max(1, min(best_end - start - 1, int(overlap_tokens * 0.75)))
        next_start = best_end - overlap_words
        start = next_start if next_start > start else best_end

    return chunks


def chunk_text_with_limit(
    title_id: str,
    header_prefix: str,
    text: str,
    count_tokens: Callable[[str], int],
    max_tokens: int = MAX_CHUNK_TOKENS,
    overlap_tokens: int = OVERLAP_TOKENS,
) -> list[dict[str, Any]]:
    """Return 1 atomic chunk if within budget, else sentence/word-split sub-chunks."""
    total_tokens = count_tokens(text)
    if total_tokens <= max_tokens:
        return [
            {
                "chunk_id": f"{title_id}#0",
                "title_id": title_id,
                "chunk_index": 0,
                "token_count": total_tokens,
                "text": text,
            }
        ]

    sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(text) if s.strip()]
    if not sentences:
        sentences = [text]

    raw_chunks: list[str] = []
    current_sents: list[str] = []

    for sent in sentences:
        candidate_body = " ".join([*current_sents, sent]).strip()
        candidate = f"{header_prefix} {candidate_body}".strip()
        if count_tokens(candidate) <= max_tokens:
            current_sents.append(sent)
            continue

        if current_sents:
            raw_chunks.append(f"{header_prefix} {' '.join(current_sents)}".strip())
            # Keep trailing sentences up to overlap_tokens
            overlap_sents: list[str] = []
            for prev in reversed(current_sents):
                test_overlap = " ".join([prev, *overlap_sents]).strip()
                if count_tokens(test_overlap) <= overlap_tokens:
                    overlap_sents.insert(0, prev)
                else:
                    break
            current_sents = overlap_sents

        single_candidate = f"{header_prefix} {sent}".strip()
        if count_tokens(single_candidate) <= max_tokens:
            with_overlap = f"{header_prefix} {' '.join([*current_sents, sent])}".strip()
            if current_sents and count_tokens(with_overlap) <= max_tokens:
                current_sents.append(sent)
            else:
                current_sents = [sent]
        else:
            # Oversized periodless sentence fallback (EC-CHK-03)
            raw_chunks.extend(
                _split_long_unit_by_words(
                    sent, header_prefix, count_tokens, max_tokens, overlap_tokens
                )
            )
            current_sents = []

    if current_sents:
        raw_chunks.append(f"{header_prefix} {' '.join(current_sents)}".strip())

    return [
        {
            "chunk_id": f"{title_id}#{idx}",
            "title_id": title_id,
            "chunk_index": idx,
            "token_count": count_tokens(chunk_text),
            "text": chunk_text,
        }
        for idx, chunk_text in enumerate(raw_chunks)
    ]


def max_pool_by_title_id(chunk_scores: list[tuple[str, float]]) -> dict[str, float]:
    """Aggregate multi-chunk similarity scores via max-pooling per title_id."""
    pooled: dict[str, float] = {}
    for chunk_id, score in chunk_scores:
        title_id = chunk_id.split("#", 1)[0]
        if title_id not in pooled or score > pooled[title_id]:
            pooled[title_id] = score
    return pooled


def _atomic_write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    with tmp_path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    os.replace(tmp_path, path)


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    os.replace(tmp_path, path)


def run_chunking(
    titles_jsonl: Path = DEFAULT_TITLES_JSONL,
    chunks_jsonl: Path = DEFAULT_CHUNKS_JSONL,
    chunk_map_json: Path = DEFAULT_CHUNK_MAP_JSON,
    max_tokens: int = MAX_CHUNK_TOKENS,
    overlap_tokens: int = OVERLAP_TOKENS,
    count_tokens: Callable[[str], int] | None = None,
) -> dict[str, Any]:
    """Generate enriched chunks for all processed titles and save outputs atomically."""
    if not titles_jsonl.exists():
        raise FileNotFoundError(f"Processed titles file not found: {titles_jsonl}")

    counter = count_tokens
    if counter is None:
        tokenizer = load_bge_tokenizer(DEFAULT_MODEL_NAME)
        counter = make_token_counter(tokenizer)

    titles = [
        json.loads(line)
        for line in titles_jsonl.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    all_chunks: list[dict[str, Any]] = []
    multi_chunk_titles = 0
    for row in titles:
        enriched = build_enriched_chunk_text(row)
        prefix = build_header_prefix(row)
        title_chunks = chunk_text_with_limit(
            title_id=row["title_id"],
            header_prefix=prefix,
            text=enriched,
            count_tokens=counter,
            max_tokens=max_tokens,
            overlap_tokens=overlap_tokens,
        )
        if len(title_chunks) > 1:
            multi_chunk_titles += 1
        for chunk in title_chunks:
            chunk["type"] = row.get("type")
            chunk["title"] = row.get("title")
            chunk["language"] = row.get("language")
            all_chunks.append(chunk)

    token_counts = sorted(c["token_count"] for c in all_chunks)
    over_limit = sum(1 for tc in token_counts if tc > HARD_MODEL_LIMIT)
    if over_limit > 0:
        raise ValueError(
            f"{over_limit} chunks exceed BGE hard limit of {HARD_MODEL_LIMIT} tokens"
        )

    _atomic_write_jsonl(chunks_jsonl, all_chunks)
    chunk_map = [
        {
            "chunk_id": c["chunk_id"],
            "title_id": c["title_id"],
            "chunk_index": c["chunk_index"],
            "token_count": c["token_count"],
        }
        for c in all_chunks
    ]
    _atomic_write_json(chunk_map_json, chunk_map)

    n = len(token_counts)
    return {
        "total_titles": len(titles),
        "total_chunks": n,
        "multi_chunk_titles": multi_chunk_titles,
        "token_stats": {
            "min": token_counts[0] if n else 0,
            "median": statistics.median(token_counts) if n else 0,
            "avg": round(sum(token_counts) / n, 1) if n else 0.0,
            "p95": token_counts[int(0.95 * n)] if n else 0,
            "max": token_counts[-1] if n else 0,
            "over_512": over_limit,
        },
        "chunks_jsonl": str(chunks_jsonl),
        "chunk_map_json": str(chunk_map_json),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Movie Buddy Phase 2 chunking")
    parser.add_argument("--titles-jsonl", type=Path, default=DEFAULT_TITLES_JSONL)
    parser.add_argument("--chunks-jsonl", type=Path, default=DEFAULT_CHUNKS_JSONL)
    parser.add_argument("--chunk-map-json", type=Path, default=DEFAULT_CHUNK_MAP_JSON)
    args = parser.parse_args()

    summary = run_chunking(
        titles_jsonl=args.titles_jsonl,
        chunks_jsonl=args.chunks_jsonl,
        chunk_map_json=args.chunk_map_json,
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
