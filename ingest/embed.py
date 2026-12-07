"""Phase 3 offline embedding & ChromaDB persistence pipeline."""

from __future__ import annotations

import argparse
import json
import os
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np
from chromadb.config import Settings as ChromaSettings
import chromadb

from app.embeddings import (
    COLLECTION_NAME,
    EMBEDDING_DIM,
    MODEL_NAME,
    l2_normalize,
    load_embedding_model,
)

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CHUNKS_JSONL = BASE_DIR / "data" / "processed" / "chunks.jsonl"
DEFAULT_TITLES_JSONL = BASE_DIR / "data" / "processed" / "titles.jsonl"
DEFAULT_WTW_JSONL = BASE_DIR / "data" / "processed" / "where_to_watch.jsonl"
DEFAULT_CHROMA_DIR = BASE_DIR / "data" / "chroma"
DEFAULT_ARTIFACTS_DIR = BASE_DIR / "artifacts"


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        raise FileNotFoundError(f"Required input file not found: {path}")
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def build_chroma_metadata(
    chunk: dict[str, Any],
    title_row: dict[str, Any],
    wtw_rows: list[dict[str, Any]],
) -> dict[str, str | int | float | bool]:
    """Build Chroma-safe scalar metadata dict (omitting None values)."""
    platforms = sorted({r["platform_group"] for r in wtw_rows if r.get("platform_group")})
    access_types = sorted({r["access_type"] for r in wtw_rows if r.get("access_type")})
    as_of_dates = sorted({r["as_of"] for r in wtw_rows if r.get("as_of")})

    meta: dict[str, str | int | float | bool] = {
        "title_id": str(chunk["title_id"]),
        "chunk_index": int(chunk["chunk_index"]),
        "token_count": int(chunk["token_count"]),
        "type": str(title_row["type"]),
        "title": str(title_row["title"]),
        "language": str(title_row["language"]),
        "industry": str(title_row["industry"]),
        "certification_in": str(title_row["certification_in"]),
        "free_to_watch": bool(title_row["free_to_watch"]),
        "has_plot": bool(title_row["has_plot"]),
        "data_as_of": str(title_row["data_as_of"]),
        "platforms": " | ".join(platforms),
        "access_types": " | ".join(access_types),
        "as_of": as_of_dates[-1] if as_of_dates else str(title_row["data_as_of"]),
    }

    optional_str_fields = (
        "original_title",
        "origin_country",
        "era",
        "length_bucket",
        "status",
        "genres",
        "mood",
        "themes",
        "intensity",
        "watch_with",
        "content_notes",
        "director_or_creator",
        "top_cast",
        "streaming_in",
    )
    for field in optional_str_fields:
        val = title_row.get(field)
        if val is not None and str(val).strip() != "":
            meta[field] = str(val)

    optional_int_fields = ("release_year", "seasons", "episodes", "vote_count")
    for field in optional_int_fields:
        val = title_row.get(field)
        if val is not None:
            meta[field] = int(val)

    optional_float_fields = ("runtime_min", "binge_hours", "rating", "popularity")
    for field in optional_float_fields:
        val = title_row.get(field)
        if val is not None:
            meta[field] = float(val)

    return meta


def _atomic_write_npy(path: Path, arr: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".npy.tmp")
    with tmp_path.open("wb") as fh:
        np.save(fh, arr)
    os.replace(tmp_path, path)


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".json.tmp")
    tmp_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    os.replace(tmp_path, path)


def run_embed_and_store(
    chunks_jsonl: Path = DEFAULT_CHUNKS_JSONL,
    titles_jsonl: Path = DEFAULT_TITLES_JSONL,
    wtw_jsonl: Path = DEFAULT_WTW_JSONL,
    chroma_dir: Path = DEFAULT_CHROMA_DIR,
    artifacts_dir: Path = DEFAULT_ARTIFACTS_DIR,
    batch_size: int = 64,
    local_files_only: bool = False,
) -> dict[str, Any]:
    """Embed all chunks using fastembed BGE-small and persist to ChromaDB."""
    chunks = _load_jsonl(chunks_jsonl)
    titles_by_id = {r["title_id"]: r for r in _load_jsonl(titles_jsonl)}
    wtw_by_id: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in _load_jsonl(wtw_jsonl):
        wtw_by_id[row["title_id"]].append(row)

    model = load_embedding_model(MODEL_NAME, local_files_only=local_files_only)
    texts = [c["text"] for c in chunks]
    raw_vecs = list(model.passage_embed(texts, batch_size=batch_size))
    embeddings = l2_normalize(np.vstack(raw_vecs).astype(np.float32))

    if embeddings.shape != (len(chunks), EMBEDDING_DIM):
        raise ValueError(
            f"Unexpected embedding shape {embeddings.shape}, expected ({len(chunks)}, {EMBEDDING_DIM})"
        )
    if not np.isfinite(embeddings).all():
        raise ValueError("Embeddings contain NaN or Inf values")

    norms = np.linalg.norm(embeddings, axis=1)
    max_norm_err = float(np.max(np.abs(norms - 1.0)))
    if max_norm_err > 1e-4:
        raise ValueError(f"L2 normalization error exceeded tolerance: {max_norm_err}")

    ids: list[str] = []
    documents: list[str] = []
    metadatas: list[dict[str, str | int | float | bool]] = []
    for chunk in chunks:
        tid = chunk["title_id"]
        if tid not in titles_by_id:
            raise KeyError(f"Chunk title_id {tid!r} missing from titles.jsonl")
        ids.append(chunk["chunk_id"])
        documents.append(chunk["text"])
        metadatas.append(
            build_chroma_metadata(chunk, titles_by_id[tid], wtw_by_id.get(tid, []))
        )

    chroma_dir.mkdir(parents=True, exist_ok=True)
    client = chromadb.PersistentClient(
        path=str(chroma_dir),
        settings=ChromaSettings(anonymized_telemetry=False),
    )
    existing = [c.name for c in client.list_collections()]
    if COLLECTION_NAME in existing:
        client.delete_collection(name=COLLECTION_NAME)

    collection = client.create_collection(
        name=COLLECTION_NAME,
        metadata={"hnsw:space": "cosine", "embedding_model": MODEL_NAME},
        embedding_function=None,
    )

    upsert_batch = 500
    emb_list = embeddings.tolist()
    for start in range(0, len(ids), upsert_batch):
        end = start + upsert_batch
        collection.add(
            ids=ids[start:end],
            embeddings=emb_list[start:end],
            documents=documents[start:end],
            metadatas=metadatas[start:end],
        )

    _atomic_write_npy(artifacts_dir / "embeddings.npy", embeddings)
    _atomic_write_json(artifacts_dir / "title_ids.json", [c["title_id"] for c in chunks])

    return {
        "model": MODEL_NAME,
        "collection": COLLECTION_NAME,
        "chroma_dir": str(chroma_dir),
        "count": collection.count(),
        "shape": list(embeddings.shape),
        "dtype": str(embeddings.dtype),
        "max_l2_norm_error": round(max_norm_err, 8),
        "embeddings_npy": str(artifacts_dir / "embeddings.npy"),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Movie Buddy Phase 3 embeddings & ChromaDB")
    parser.add_argument("--chunks-jsonl", type=Path, default=DEFAULT_CHUNKS_JSONL)
    parser.add_argument("--titles-jsonl", type=Path, default=DEFAULT_TITLES_JSONL)
    parser.add_argument("--wtw-jsonl", type=Path, default=DEFAULT_WTW_JSONL)
    parser.add_argument("--chroma-dir", type=Path, default=DEFAULT_CHROMA_DIR)
    parser.add_argument("--artifacts-dir", type=Path, default=DEFAULT_ARTIFACTS_DIR)
    parser.add_argument("--local-only", action="store_true")
    args = parser.parse_args()

    summary = run_embed_and_store(
        chunks_jsonl=args.chunks_jsonl,
        titles_jsonl=args.titles_jsonl,
        wtw_jsonl=args.wtw_jsonl,
        chroma_dir=args.chroma_dir,
        artifacts_dir=args.artifacts_dir,
        local_files_only=args.local_only,
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
