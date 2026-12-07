"""Application configuration and structured logging setup."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    """Runtime settings loaded from environment variables."""

    groq_api_key: str
    groq_model: str
    groq_temperature: float
    groq_max_tokens: int
    groq_timeout_seconds: float
    embedding_model: str
    artifacts_dir: Path
    chroma_dir: Path
    chroma_collection: str
    max_results: int
    max_query_chars: int
    llm_cache_maxsize: int
    session_ttl_seconds: int
    log_level: str

    @property
    def has_groq_key(self) -> bool:
        """Return True when a real non-placeholder Groq API key is configured."""
        key = self.groq_api_key.strip()
        return bool(key) and key != "your_groq_api_key_here"


def load_settings(env_file: Path | None = None) -> Settings:
    """Load environment configuration without logging secret values."""
    target_env = env_file if env_file is not None else BASE_DIR / ".env"
    if target_env.exists():
        load_dotenv(dotenv_path=target_env, override=False)

    raw_artifacts = os.getenv("ARTIFACTS_DIR", "artifacts").strip() or "artifacts"
    artifacts_path = Path(raw_artifacts)
    if not artifacts_path.is_absolute():
        artifacts_path = BASE_DIR / artifacts_path

    raw_chroma = os.getenv("CHROMA_DIR", "data/chroma").strip() or "data/chroma"
    chroma_path = Path(raw_chroma)
    if not chroma_path.is_absolute():
        chroma_path = BASE_DIR / chroma_path

    log_level = os.getenv("LOG_LEVEL", "INFO").strip().upper() or "INFO"
    if log_level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
        log_level = "INFO"

    return Settings(
        groq_api_key=os.getenv("GROQ_API_KEY", "").strip(),
        groq_model=os.getenv("GROQ_MODEL", "openai/gpt-oss-20b").strip()
        or "openai/gpt-oss-20b",
        groq_temperature=_env_float("GROQ_TEMPERATURE", 0.2),
        groq_max_tokens=_env_int("GROQ_MAX_TOKENS", 500),
        groq_timeout_seconds=_env_float("GROQ_TIMEOUT_SECONDS", 8.0),
        embedding_model=os.getenv("EMBEDDING_MODEL", "BAAI/bge-small-en-v1.5").strip()
        or "BAAI/bge-small-en-v1.5",
        artifacts_dir=artifacts_path,
        chroma_dir=chroma_path,
        chroma_collection=os.getenv("CHROMA_COLLECTION", "movie_buddy_titles").strip()
        or "movie_buddy_titles",
        max_results=max(1, min(5, _env_int("MAX_RESULTS", 5))),
        max_query_chars=max(50, _env_int("MAX_QUERY_CHARS", 500)),
        llm_cache_maxsize=max(16, _env_int("LLM_CACHE_MAXSIZE", 256)),
        session_ttl_seconds=max(60, _env_int("SESSION_TTL_SECONDS", 1800)),
        log_level=log_level,
    )


def configure_logging(level: str = "INFO") -> logging.Logger:
    """Configure root logger for clean console output."""
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    logger = logging.getLogger("movie_buddy")
    logger.setLevel(getattr(logging, level, logging.INFO))
    return logger
