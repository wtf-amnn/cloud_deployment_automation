"""Unit tests for the sample application routes."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import APP_NAME, APP_VERSION, create_app  # noqa: E402


def test_health_endpoint_returns_200_and_uptime() -> None:
    app = create_app()
    client = app.test_client()

    response = client.get("/health")

    assert response.status_code == 200
    body = response.get_json()
    assert body["status"] == "healthy"
    assert body["app"] == APP_NAME
    assert body["version"] == APP_VERSION
    assert isinstance(body["uptime_seconds"], (int, float))
    assert body["uptime_seconds"] >= 0


def test_index_endpoint_shows_app_name_and_version() -> None:
    app = create_app()
    client = app.test_client()

    response = client.get("/")

    assert response.status_code == 200
    text = response.get_data(as_text=True)
    assert APP_NAME in text
    assert APP_VERSION in text
    assert "/health" in text
