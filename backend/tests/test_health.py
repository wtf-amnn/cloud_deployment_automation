"""Phase 1 backend smoke tests."""

from datetime import datetime

from fastapi.testclient import TestClient

from app import __version__
from app.main import app


def test_trivial_sanity() -> None:
    """Confirm the pytest test harness is wired up and runs cleanly."""
    assert 1 + 1 == 2


def test_health_endpoint_returns_expected_payload() -> None:
    """GET /api/v1/health should return 200 with status, timestamp, and version."""
    client = TestClient(app)
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "healthy"
    assert body["version"] == __version__
    assert "timestamp" in body
    # Ensure timestamp parses as valid ISO-8601
    parsed = datetime.fromisoformat(body["timestamp"])
    assert parsed.tzinfo is not None
