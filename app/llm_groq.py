"""Phase 5 Groq free-tier generator with LRU cache and deterministic fallback."""

from __future__ import annotations

import json
import logging
from collections import OrderedDict
from typing import Any

from groq import Groq

from app.prompts import (
    DEFAULT_GROQ_MODEL,
    DEFAULT_MAX_TOKENS,
    DEFAULT_TEMPERATURE,
    SYSTEM_PROMPT,
    build_compact_user_payload,
)

logger = logging.getLogger("movie_buddy.llm")

MAX_CACHE_ENTRIES = 256


class GroqRecommender:
    """Generate grounded explanations using Groq free tier with zero-RAM-bloat fallback."""

    def __init__(
        self,
        api_key: str = "",
        model: str = DEFAULT_GROQ_MODEL,
        temperature: float = DEFAULT_TEMPERATURE,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        timeout: float = 8.0,
        client: Any | None = None,
    ) -> None:
        self.api_key = (api_key or "").strip()
        self.model = (model or DEFAULT_GROQ_MODEL).strip()
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout = timeout
        self._client = client
        self._cache: OrderedDict[tuple[str, tuple[str, ...]], dict[str, Any]] = (
            OrderedDict()
        )

    @property
    def is_configured(self) -> bool:
        if self._client is not None:
            return True
        return bool(self.api_key) and self.api_key != "your_groq_api_key_here"

    def _get_client(self) -> Any:
        if self._client is None:
            self._client = Groq(api_key=self.api_key, timeout=self.timeout)
        return self._client

    def _cache_get(self, key: tuple[str, tuple[str, ...]]) -> dict[str, Any] | None:
        if key not in self._cache:
            return None
        self._cache.move_to_end(key)
        return self._cache[key]

    def _cache_set(self, key: tuple[str, tuple[str, ...]], value: dict[str, Any]) -> None:
        self._cache[key] = value
        self._cache.move_to_end(key)
        while len(self._cache) > MAX_CACHE_ENTRIES:
            self._cache.popitem(last=False)

    def _deterministic_fallback(
        self,
        retrieval_result: dict[str, Any],
        reason: str,
    ) -> dict[str, Any]:
        """Build a 100% grounded response without calling Groq."""
        cards = retrieval_result.get("results", [])
        relaxations = retrieval_result.get("relaxations", [])

        if not cards:
            advice = (
                "Try relaxing one filter: "
                + "; ".join(
                    f"{r['label']} ({r['matching_count']} matches)" for r in relaxations[:3]
                )
                if relaxations
                else "Try broadening your language, runtime, or access constraints."
            )
            return {
                "status": "no_match",
                "summary": "No titles in the Movie Buddy dataset match all of your constraints.",
                "relaxation_advice": advice,
                "relaxations": relaxations,
                "recommendations": [],
                "generation_source": f"fallback:{reason}",
            }

        return {
            "status": "ok",
            "summary": f"Found {len(cards)} matching title(s) in India from the Movie Buddy dataset.",
            "relaxation_advice": None,
            "relaxations": [],
            "recommendations": cards,
            "generation_source": f"fallback:{reason}",
        }

    def generate(self, retrieval_result: dict[str, Any]) -> dict[str, Any]:
        """Enrich retrieval results with Groq explanations, falling back cleanly on any error."""
        query = (retrieval_result.get("query") or "").strip()
        cards: list[dict[str, Any]] = retrieval_result.get("results", [])
        relaxations: list[dict[str, Any]] = retrieval_result.get("relaxations", [])

        if not self.is_configured:
            return self._deterministic_fallback(retrieval_result, "missing_api_key")

        cache_key = (query.lower(), tuple(c["title_id"] for c in cards))
        cached = self._cache_get(cache_key)
        if cached is not None:
            return {**cached, "cache_hit": True}

        user_msg = build_compact_user_payload(query, cards, relaxations)
        try:
            client = self._get_client()
            completion = client.chat.completions.create(
                model=self.model,
                temperature=self.temperature,
                max_tokens=self.max_tokens,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user_msg},
                ],
            )
            raw_content = completion.choices[0].message.content or ""
            parsed_json = json.loads(raw_content)
        except Exception as exc:
            logger.warning("Groq generation fallback triggered: %s", type(exc).__name__)
            return self._deterministic_fallback(retrieval_result, type(exc).__name__)

        if not cards:
            advice = str(parsed_json.get("relaxation_advice") or "").strip()
            if not advice:
                return self._deterministic_fallback(retrieval_result, "empty_advice")
            result = {
                "status": "no_match",
                "summary": str(
                    parsed_json.get("summary")
                    or "No titles in the Movie Buddy dataset match all of your constraints."
                ),
                "relaxation_advice": advice,
                "relaxations": relaxations,
                "recommendations": [],
                "generation_source": f"groq:{self.model}",
                "cache_hit": False,
            }
            self._cache_set(cache_key, result)
            return result

        # Map only grounded title_ids returned by retriever (EC-LLM-06 / FR1)
        valid_ids = {c["title_id"] for c in cards}
        reasons_by_id: dict[str, str] = {}
        for item in parsed_json.get("recommendations", []) or []:
            if not isinstance(item, dict):
                continue
            tid = item.get("title_id")
            why = str(item.get("why_it_matches") or "").strip()
            if tid in valid_ids and why:
                reasons_by_id[tid] = why

        enriched_cards: list[dict[str, Any]] = []
        for card in cards:
            tid = card["title_id"]
            updated = dict(card)
            if tid in reasons_by_id:
                updated["why_it_matches"] = reasons_by_id[tid]
            enriched_cards.append(updated)

        result = {
            "status": "ok",
            "summary": str(
                parsed_json.get("summary")
                or f"Found {len(enriched_cards)} matching title(s) in India."
            ),
            "relaxation_advice": None,
            "relaxations": [],
            "recommendations": enriched_cards,
            "generation_source": f"groq:{self.model}",
            "cache_hit": False,
        }
        self._cache_set(cache_key, result)
        return result
