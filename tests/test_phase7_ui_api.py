"""Phase 7 end-to-end API and UI integration tests."""

from __future__ import annotations

import asyncio

import httpx

from app.main import create_app


async def _run_e2e_checks() -> None:
    app = create_app()
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            health = await client.get("/health")
            assert health.status_code == 200
            h_json = health.json()
            assert h_json["status"] == "ok"
            assert h_json["chroma_dir_exists"] is True

            home = await client.get("/")
            assert home.status_code == 200
            assert "Movie Buddy" in home.text
            assert "/api/recommend" in home.text

            # Matching query
            rec = await client.post(
                "/api/recommend",
                json={
                    "query": "Something light about friendship, Kannada or Hindi, under 2 hours, free to watch",
                    "filters": [],
                },
            )
            assert rec.status_code == 200
            data = rec.json()
            assert data["status"] == "ok"
            assert 1 <= len(data["recommendations"]) <= 5
            first = data["recommendations"][0]
            assert first["as_of"] == "2026-11-21"
            assert "where_to_watch" in first and len(first["where_to_watch"]) >= 1

            # Zero-match query
            empty = await client.post(
                "/api/recommend",
                json={"query": "French series under 1 hour free on aha", "filters": []},
            )
            assert empty.status_code == 200
            empty_data = empty.json()
            assert empty_data["status"] == "no_match"
            assert empty_data["recommendations"] == []
            assert len(empty_data["relaxations"]) >= 1

            # Pre-retrieval guardrail block
            blocked = await client.post(
                "/api/recommend",
                json={"query": "Give me a torrent link for Kantara", "filters": []},
            )
            assert blocked.status_code == 200
            assert blocked.json()["status"] == "blocked_piracy"
            assert blocked.json()["recommendations"] == []


def test_ui_and_recommend_end_to_end() -> None:
    """Verify GET /, GET /health, and POST /api/recommend end-to-end."""
    asyncio.run(_run_e2e_checks())
