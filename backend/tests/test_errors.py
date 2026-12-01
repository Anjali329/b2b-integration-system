"""
tests/test_errors.py
────────────────────
Tests verifying centralized error handling across the application:
  • 404 Not Found on invalid API routes
  • 422 Unprocessable Entity on schema validation failures
  • 400/404 on domain AppExceptions
  • 500 Internal Server Error masking on unexpected exceptions
"""
from fastapi.testclient import TestClient
from app.main import app


def test_invalid_route_returns_404_json():
    """Accessing an unknown route must return structured 404 error JSON."""
    with TestClient(app) as client:
        response = client.get("/api/v1/invalid-route-that-does-not-exist")
        assert response.status_code == 404
        data = response.json()
        assert data["success"] is False
        assert data["error"]["code"] == "NOT_FOUND"
        assert "timestamp" in data


def test_validation_error_on_invalid_payload():
    """Sending invalid request body must return structured 422 error JSON with details."""
    with TestClient(app) as client:
        # Invalid body: message is too short (< 3 chars) and transaction_type is invalid
        invalid_payload = {
            "message": "x",
            "transaction_type": "INVALID_TYPE",
        }
        response = client.post("/api/v1/system/diagnostic-ping", json=invalid_payload)
        assert response.status_code == 422
        data = response.json()
        assert data["success"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"
        assert isinstance(data["error"]["details"], list)
        assert len(data["error"]["details"]) > 0


def test_domain_bad_request_exception():
    """Known domain exceptions must return the appropriate status code and error code."""
    with TestClient(app) as client:
        response = client.get("/api/v1/system/test-app-error?error_type=bad_request")
        assert response.status_code == 400
        data = response.json()
        assert data["success"] is False
        assert data["error"]["code"] == "BAD_REQUEST"


def test_domain_not_found_exception():
    """Known domain NotFoundError must return 404."""
    with TestClient(app) as client:
        response = client.get("/api/v1/system/test-app-error?error_type=not_found")
        assert response.status_code == 404
        data = response.json()
        assert data["success"] is False
        assert data["error"]["code"] == "NOT_FOUND"


def test_unhandled_server_error_sanitization():
    """Unhandled server errors must return 500 without leaking stack trace or internal state."""
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/api/v1/system/test-unhandled-error")
        assert response.status_code == 500
        data = response.json()
        assert data["success"] is False
        assert data["error"]["code"] == "INTERNAL_SERVER_ERROR"
        # Verify no traceback or code variables leaked to the client
        assert "ZeroDivisionError" not in data["error"]["message"]
        assert "division by zero" not in data["error"]["message"]
