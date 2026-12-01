"""
tests/test_system.py
────────────────────
Tests for system endpoints, request validation, and dependency injection.
"""
from fastapi.testclient import TestClient
from app.main import app


def test_diagnostic_ping_success():
    """Verify diagnostic ping succeeds when provided valid payload."""
    with TestClient(app) as client:
        payload = {
            "message": "Valid EDI transaction validation test",
            "transaction_type": "EDI",
            "echo_timestamp": True,
        }
        headers = {"X-Request-ID": "custom-trace-id-1234"}
        response = client.post(
            "/api/v1/system/diagnostic-ping",
            json=payload,
            headers=headers,
        )
        assert response.status_code == 200
        data = response.json()
        assert data["received_message"] == payload["message"]
        assert data["transaction_type"] == "EDI"
        assert data["status"] == "processed"
        assert data["server_time"] is not None


def test_docs_and_openapi_schema():
    """Verify OpenAPI interactive docs endpoints are reachable."""
    with TestClient(app) as client:
        docs_resp = client.get("/docs")
        assert docs_resp.status_code == 200

        openapi_resp = client.get("/openapi.json")
        assert openapi_resp.status_code == 200
        spec = openapi_resp.json()
        assert "paths" in spec
        assert "/api/health" in spec["paths"]
        assert "/api/v1/health" in spec["paths"]
        assert "/api/v1/system/diagnostic-ping" in spec["paths"]
