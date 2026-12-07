"""Phase 3 tests for fastembed BGE-small embeddings and ChromaDB persistence."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from app.embeddings import (
    COLLECTION_NAME,
    EMBEDDING_DIM,
    encode_query,
    get_chroma_collection,
    load_embedding_model,
    query_chroma,
)
from ingest.embed import DEFAULT_ARTIFACTS_DIR, DEFAULT_CHROMA_DIR


def test_chroma_collection_and_embeddings_parity() -> None:
    """Verify data/chroma stores all 3,000 chunks with valid vectors and metadata."""
    assert DEFAULT_CHROMA_DIR.exists(), "Run python -m ingest.embed first"
    collection = get_chroma_collection(DEFAULT_CHROMA_DIR, COLLECTION_NAME)
    assert collection.count() == 3000

    npy_path = DEFAULT_ARTIFACTS_DIR / "embeddings.npy"
    assert npy_path.exists()
    arr = np.load(npy_path)
    assert arr.shape == (3000, EMBEDDING_DIM)
    assert arr.dtype == np.float32
    assert np.isfinite(arr).all()
    norms = np.linalg.norm(arr, axis=1)
    assert np.max(np.abs(norms - 1.0)) < 1e-4

    title_ids = json.loads((DEFAULT_ARTIFACTS_DIR / "title_ids.json").read_text("utf-8"))
    assert len(title_ids) == 3000

    # Check sample metadata integrity (including NULL runtime_min omission on Family Guy)
    sample = collection.get(ids=["tv_1434#0", "m_1726#0"], include=["metadatas", "embeddings"])
    assert len(sample["ids"]) == 2
    meta_by_id = dict(zip(sample["ids"], sample["metadatas"]))
    assert meta_by_id["tv_1434#0"]["title"] == "Family Guy"
    assert "runtime_min" not in meta_by_id["tv_1434#0"]
    assert meta_by_id["m_1726#0"]["title"] == "Iron Man"
    assert meta_by_id["m_1726#0"]["runtime_min"] == 126.0
    assert meta_by_id["m_1726#0"]["data_as_of"] == "2026-11-21"


def test_semantic_sanity_queries_against_chroma() -> None:
    """Verify fastembed query encoding retrieves relevant titles from ChromaDB."""
    collection = get_chroma_collection(DEFAULT_CHROMA_DIR, COLLECTION_NAME)
    model = load_embedding_model(local_files_only=True)

    q1 = encode_query("light feel good movie about friendship", model)
    assert q1.shape == (EMBEDDING_DIM,)
    res1 = query_chroma(collection, q1, n_results=10)
    metas1 = res1["metadatas"][0]
    assert len(metas1) == 10
    assert any(
        "Friendship" in (m.get("themes") or "")
        or "friendship" in (doc or "").lower()
        for m, doc in zip(metas1, res1["documents"][0])
    )

    q2 = encode_query("dark Korean thriller", model)
    res2 = query_chroma(
        collection,
        q2,
        n_results=10,
        where={"language": "Korean"},
    )
    metas2 = res2["metadatas"][0]
    assert len(metas2) == 10
    assert all(m["language"] == "Korean" for m in metas2)
