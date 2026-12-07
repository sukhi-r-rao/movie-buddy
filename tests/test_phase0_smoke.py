"""Phase 0 smoke tests for setup, config, and /health endpoint."""

from fastapi.testclient import TestClient

from app.main import create_app


def test_health_endpoint_returns_ok() -> None:
    """Verify FastAPI boots and /health returns 200 OK."""
    app = create_app()
    with TestClient(app) as client:
        response = client.get("/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["artifacts_dir_exists"] is True
    assert isinstance(payload["groq_configured"], bool)
