"""FastAPI entrypoint serving UI/index.html and Phase 6 guarded /api/recommend."""

from __future__ import annotations

import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from app.config import BASE_DIR, Settings, configure_logging, load_settings
from app.guardrails import run_guarded_recommendation
from app.llm_groq import GroqRecommender

UI_INDEX_PATH = BASE_DIR / "UI" / "index.html"


class RecommendRequest(BaseModel):
    """Request body for /api/recommend."""

    query: str = ""
    filters: list[str] = Field(default_factory=list)


def _merge_query_and_filters(query: str, filters: list[str]) -> str:
    """Append selected UI filter pills only if not already present in the query."""
    base = (query or "").strip()
    if not filters:
        return base

    filter_phrases = {
        "Free only": "free to watch",
        "Family-safe": "family safe",
        "Movies": "movie",
        "Series": "series",
    }
    lower_base = base.lower()
    extras: list[str] = []
    langs: list[str] = []
    lang_names = {
        "Kannada",
        "Hindi",
        "Tamil",
        "Telugu",
        "Malayalam",
        "English",
        "Korean",
    }
    for f in filters:
        if f in lang_names:
            if f.lower() not in lower_base:
                langs.append(f)
        else:
            phrase = filter_phrases.get(f, f)
            if phrase.lower() not in lower_base and f.lower() not in lower_base:
                extras.append(phrase)

    if langs:
        extras.append(" or ".join(langs))

    if not base:
        return ", ".join(extras)
    if not extras:
        return base
    return f"{base}, {', '.join(extras)}"


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize config, Groq client, and lazy retriever lock at startup."""
    settings: Settings = load_settings()
    logger = configure_logging(settings.log_level)
    app.state.settings = settings

    db_path = settings.artifacts_dir / "catalog.db"
    manifest_path = settings.artifacts_dir / "manifest.json"

    generator = GroqRecommender(
        api_key=settings.groq_api_key,
        model=settings.groq_model,
        temperature=settings.groq_temperature,
        max_tokens=settings.groq_max_tokens,
        timeout=settings.groq_timeout_seconds,
    )

    app.state.retriever = None
    app.state.retriever_lock = threading.Lock()
    app.state.generator = generator
    app.state.db_path = db_path
    app.state.manifest_path = manifest_path
    logger.info(
        "Movie Buddy booted | db_exists=%s | chroma_exists=%s | groq_configured=%s | model=%s",
        db_path.exists(),
        settings.chroma_dir.exists(),
        settings.has_groq_key,
        settings.groq_model,
    )
    yield


def _get_or_init_retriever(application: FastAPI) -> Any:
    """Thread-safe lazy initialization of MovieBuddyRetriever on first query."""
    if application.state.retriever is not None:
        return application.state.retriever
    with application.state.retriever_lock:
        if application.state.retriever is not None:
            return application.state.retriever
        from app.retriever import MovieBuddyRetriever

        settings: Settings = application.state.settings
        db_path: Path = application.state.db_path
        manifest_path: Path = application.state.manifest_path
        if db_path.exists() and settings.chroma_dir.exists():
            application.state.retriever = MovieBuddyRetriever(
                db_path=db_path,
                chroma_dir=settings.chroma_dir,
                manifest_path=manifest_path,
                local_files_only=True,
            )
    return application.state.retriever


def create_app() -> FastAPI:
    """Build and configure the FastAPI application."""
    application = FastAPI(
        title="Movie Buddy",
        description="Vibe-based movie and series recommender for India",
        version="0.1.0",
        lifespan=lifespan,
    )
    application.add_middleware(GZipMiddleware, minimum_size=500)

    @application.get("/health")
    def health() -> dict[str, object]:
        settings: Settings = application.state.settings
        db_ready = application.state.db_path.exists()
        chroma_ready = settings.chroma_dir.exists()
        return {
            "status": "ok" if (db_ready and chroma_ready) else "degraded",
            "artifacts_dir_exists": settings.artifacts_dir.exists(),
            "chroma_dir_exists": chroma_ready,
            "retriever_loaded": application.state.retriever is not None,
            "groq_configured": settings.has_groq_key,
            "groq_model": settings.groq_model,
        }

    @application.get("/", response_model=None)
    def serve_index() -> FileResponse | JSONResponse:
        if not UI_INDEX_PATH.exists():
            return JSONResponse(
                {"error": "UI/index.html not found"}, status_code=404
            )
        return FileResponse(UI_INDEX_PATH, media_type="text/html; charset=utf-8")

    @application.post("/api/recommend")
    def recommend(payload: RecommendRequest) -> dict[str, Any]:
        retriever = _get_or_init_retriever(application)
        generator = application.state.generator
        settings: Settings = application.state.settings
        db_path: Path = application.state.db_path

        if retriever is None:
            return {
                "status": "error",
                "summary": "Catalog index is not initialized yet.",
                "relaxation_advice": None,
                "relaxations": [],
                "recommendations": [],
                "generation_source": "system",
            }

        combined_query = _merge_query_and_filters(payload.query, payload.filters)
        result = run_guarded_recommendation(
            raw_query=combined_query,
            retriever=retriever,
            generator=generator,
            db_path=db_path,
            max_query_chars=settings.max_query_chars,
            max_results=settings.max_results,
        )
        result["effective_query"] = combined_query
        return result

    return application


app = create_app()
