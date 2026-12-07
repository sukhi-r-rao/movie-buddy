"""Phase 5 tests for Groq generation, prompt config, caching, and resilient fallbacks."""

from __future__ import annotations

import json
from types import SimpleNamespace

from app.llm_groq import GroqRecommender
from app.prompts import DEFAULT_GROQ_MODEL, DEFAULT_MAX_TOKENS, DEFAULT_TEMPERATURE, SYSTEM_PROMPT
from app.retriever import MovieBuddyRetriever


class _MockCompletions:
    def __init__(self, handler) -> None:
        self._handler = handler
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self._handler(kwargs)


class _MockGroqClient:
    def __init__(self, handler) -> None:
        self.chat = SimpleNamespace(completions=_MockCompletions(handler))


def _fake_response(payload: dict) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload)))]
    )


def test_groq_config_and_system_prompt_rules() -> None:
    """Verify openai/gpt-oss-20b, temperature 0.2, max_tokens 500, and grounding rules."""
    assert DEFAULT_GROQ_MODEL == "openai/gpt-oss-20b"
    assert DEFAULT_TEMPERATURE == 0.2
    assert DEFAULT_MAX_TOKENS == 500
    assert "ONLY titles present in the `candidates` JSON array" in SYSTEM_PROMPT
    assert "If `candidates` is empty" in SYSTEM_PROMPT


def test_groq_enrichment_ignores_hallucinated_ids_and_caches() -> None:
    """Groq enriches valid title_ids, drops fake IDs, and caches repeated queries."""
    retriever = MovieBuddyRetriever(local_files_only=True)
    retrieval_res = retriever.retrieve("dark Korean thriller series on Netflix")
    first_id = retrieval_res["results"][0]["title_id"]

    mock_client = _MockGroqClient(
        lambda kw: _fake_response(
            {
                "status": "ok",
                "summary": "Top Korean thrillers streaming on Netflix India.",
                "recommendations": [
                    {
                        "title_id": first_id,
                        "why_it_matches": "Dark Korean thriller series streaming on Netflix India.",
                    },
                    {
                        "title_id": "m_FAKE_999999",
                        "why_it_matches": "Hallucinated title that must be ignored.",
                    },
                ],
            }
        )
    )

    gen = GroqRecommender(client=mock_client)
    out1 = gen.generate(retrieval_res)
    assert out1["status"] == "ok"
    assert out1["generation_source"] == "groq:openai/gpt-oss-20b"
    assert out1["recommendations"][0]["why_it_matches"] == (
        "Dark Korean thriller series streaming on Netflix India."
    )
    assert all(c["title_id"] != "m_FAKE_999999" for c in out1["recommendations"])

    call_kwargs = mock_client.chat.completions.calls[0]
    assert call_kwargs["model"] == "openai/gpt-oss-20b"
    assert call_kwargs["temperature"] == 0.2
    assert call_kwargs["max_tokens"] == 500

    # Second identical call hits LRU cache (0 extra Groq API calls)
    out2 = gen.generate(retrieval_res)
    assert out2["cache_hit"] is True
    assert len(mock_client.chat.completions.calls) == 1


def test_groq_429_and_no_match_fallback() -> None:
    """Rate limit (429) and zero-match queries fall back cleanly without errors."""
    retriever = MovieBuddyRetriever(local_files_only=True)
    match_res = retriever.retrieve(
        "Something light about friendship, Kannada or Hindi, under 2 hours, free to watch"
    )
    no_match_res = retriever.retrieve("French series under 1 hour free on aha")

    def _raise_429(_kw):
        raise RuntimeError("429 Too Many Requests")

    gen_429 = GroqRecommender(client=_MockGroqClient(_raise_429))
    out_match = gen_429.generate(match_res)
    assert out_match["status"] == "ok"
    assert out_match["generation_source"] == "fallback:RuntimeError"
    assert 1 <= len(out_match["recommendations"]) <= 5

    out_empty = gen_429.generate(no_match_res)
    assert out_empty["status"] == "no_match"
    assert out_empty["recommendations"] == []
    assert len(out_empty["relaxations"]) >= 1
