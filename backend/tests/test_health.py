"""
tests/test_health.py
────────────────────
Integration and unit tests for health endpoints.
Verifies /api/health (Phase 1 React frontend compatibility),
/api/v1/health, and /api/v1/health/db.
"""
from fastapi.testclient import TestClient
from app.main import app
from app.core.config import settings
from app.services.health_service import health_service
from app.schemas.common import HealthResponse, DatabaseHealthResponse


def test_health_service_direct():
    """Unit test: health_service returns a valid HealthResponse schema."""
    resp = health_service.get_health_status()
    assert isinstance(resp, HealthResponse)
    assert resp.status == "healthy"
    assert resp.app == settings.APP_NAME
    assert resp.version == settings.APP_VERSION
    assert resp.environment == settings.ENVIRONMENT
    assert len(resp.timestamp) > 0


def test_legacy_api_health_endpoint():
    """Integration test: GET /api/health returns HTTP 200 (preserves React frontend compatibility)."""
    with TestClient(app) as client:
        response = client.get("/api/health")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "healthy"
        assert data["app"] == settings.APP_NAME
        assert data["version"] == settings.APP_VERSION
        assert data["environment"] == settings.ENVIRONMENT
        assert "timestamp" in data


def test_versioned_api_v1_health_endpoint():
    """Integration test: GET /api/v1/health returns HTTP 200."""
    with TestClient(app) as client:
        response = client.get("/api/v1/health")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "healthy"
        assert data["app"] == settings.APP_NAME
        assert data["version"] == settings.APP_VERSION


def test_database_health_endpoint():
    """Integration test: GET /api/v1/health/db returns DatabaseHealthResponse schema."""
    with TestClient(app) as client:
        response = client.get("/api/v1/health/db")
        assert response.status_code == 200
        data = response.json()
        assert "status" in data
        assert "database" in data
        assert "timestamp" in data
        assert data["status"] in ("healthy", "degraded")


def test_root_endpoint_metadata():
    """Integration test: GET / returns metadata and links to /docs and /api/health."""
    with TestClient(app) as client:
        response = client.get("/")
        assert response.status_code == 200
        data = response.json()
        assert data["docs"] == "/docs"
        assert data["health"] == "/api/health"
        assert data["api_v1"] == "/api/v1/health"
