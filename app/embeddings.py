"""Online and shared embedding + ChromaDB query utilities (PyTorch-free CPU/ONNX)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import chromadb
import numpy as np
from chromadb.config import Settings as ChromaSettings
from fastembed import TextEmbedding

MODEL_NAME = "BAAI/bge-small-en-v1.5"
COLLECTION_NAME = "movie_buddy_titles"
EMBEDDING_DIM = 384
BGE_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


def l2_normalize(vectors: np.ndarray) -> np.ndarray:
    """L2-normalize 1D or 2D float32 vectors safely."""
    arr = np.asarray(vectors, dtype=np.float32)
    if arr.ndim == 1:
        norm = float(np.linalg.norm(arr))
        return arr if norm == 0.0 else (arr / norm).astype(np.float32)
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    norms = np.where(norms == 0.0, 1.0, norms)
    return (arr / norms).astype(np.float32)


def load_embedding_model(
    model_name: str = MODEL_NAME,
    local_files_only: bool = False,
) -> TextEmbedding:
    """Load fastembed ONNX TextEmbedding model on CPU, falling back to download if uncached."""
    cache_dir = os.getenv("FASTEMBED_CACHE_PATH", "").strip() or None
    if local_files_only:
        try:
            return TextEmbedding(
                model_name=model_name,
                cache_dir=cache_dir,
                local_files_only=True,
            )
        except Exception:
            pass
    return TextEmbedding(
        model_name=model_name,
        cache_dir=cache_dir,
        local_files_only=False,
    )


def encode_query(query: str, model: TextEmbedding) -> np.ndarray:
    """Encode a user vibe query into an L2-normalized 384-d float32 vector."""
    clean_q = (query or "").strip()
    if not clean_q:
        return np.zeros((EMBEDDING_DIM,), dtype=np.float32)
    prefixed = f"{BGE_QUERY_PREFIX}{clean_q}"
    vec = next(iter(model.query_embed([prefixed])))
    return l2_normalize(np.asarray(vec, dtype=np.float32))


def get_chroma_client(chroma_dir: Path) -> chromadb.ClientAPI:
    """Open a PersistentClient with telemetry disabled."""
    chroma_dir.mkdir(parents=True, exist_ok=True)
    return chromadb.PersistentClient(
        path=str(chroma_dir),
        settings=ChromaSettings(anonymized_telemetry=False),
    )


def get_chroma_collection(
    chroma_dir: Path,
    collection_name: str = COLLECTION_NAME,
):
    """Open existing Chroma collection without attaching a default embedding function."""
    client = get_chroma_client(chroma_dir)
    return client.get_collection(name=collection_name, embedding_function=None)


def query_chroma(
    collection: Any,
    query_vec: np.ndarray,
    n_results: int = 10,
    where: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Query ChromaDB with a precomputed query embedding and optional metadata filter."""
    kwargs: dict[str, Any] = {
        "query_embeddings": [query_vec.tolist()],
        "n_results": n_results,
        "include": ["metadatas", "documents", "distances"],
    }
    if where:
        kwargs["where"] = where
    return collection.query(**kwargs)
