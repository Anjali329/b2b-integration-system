"""
app/api/routes/system.py
────────────────────────
System operational and diagnostic endpoints.

Provides:
  • POST /system/diagnostic-ping — tests Pydantic request body validation.
  • GET /system/test-app-error — tests centralized AppException handling (HTTP 400).
  • GET /system/test-unhandled-error — tests global 500 error sanitization.
"""
from fastapi import APIRouter, Depends, Query
from app.dependencies.common import get_request_id
from app.core.exceptions import BadRequestError, NotFoundError
from app.schemas.system import DiagnosticPingRequest, DiagnosticPingResponse
from app.services.system_service import system_service

router = APIRouter(prefix="/system", tags=["System Diagnostics"])


@router.post(
    "/diagnostic-ping",
    response_model=DiagnosticPingResponse,
    summary="Diagnostic Validation Test",
    description="Validates incoming payload against schema rules (min_length, literal values).",
)
def diagnostic_ping(
    payload: DiagnosticPingRequest,
    request_id: str = Depends(get_request_id),
) -> DiagnosticPingResponse:
    """Processes validated payload via system service."""
    return system_service.process_diagnostic_ping(payload)


@router.get(
    "/test-app-error",
    summary="Simulate Known Application Error",
    description="Demonstrates centralized AppException handling returning clean structured JSON.",
)
def test_app_error(
    error_type: str = Query("bad_request", enum=["bad_request", "not_found"]),
):
    """Throws a domain exception to verify standardized error response format."""
    if error_type == "not_found":
        raise NotFoundError("The requested diagnostic entity could not be found.")
    raise BadRequestError("Invalid diagnostic parameter received.")


@router.get(
    "/test-unhandled-error",
    summary="Simulate Unhandled Server Error",
    description="Demonstrates safe 500 internal error masking without leaking internal state.",
)
def test_unhandled_error():
    """Triggers an unhandled division by zero to verify 500 masking."""
    return 1 / 0
