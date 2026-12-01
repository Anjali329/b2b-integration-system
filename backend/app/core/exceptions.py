"""
app/core/exceptions.py
──────────────────────
Centralized application exceptions and error handlers.

Key benefits:
  • Consistent API error contract: All errors return the same JSON envelope.
  • Safety: Unhandled 500 errors log the full stack trace internally but
    never leak database credentials, file paths, or system internals to the client.
  • Clean status codes: 400 (Bad Request), 404 (Not Found), 422 (Validation),
    500 (Internal Error).
"""
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging_config import get_logger

logger = get_logger(__name__)


# ── Base Application Exception ────────────────────────────────────────────────
class AppException(Exception):
    """
    Base exception for all domain and operational errors.
    All custom business exceptions inherit from this class.
    """
    def __init__(
        self,
        message: str,
        status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR,
        error_code: str = "INTERNAL_SERVER_ERROR",
        details: Optional[Any] = None,
    ):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.error_code = error_code
        self.details = details


# ── Specific Domain Exceptions ────────────────────────────────────────────────
class NotFoundError(AppException):
    """Raised when a requested resource does not exist (HTTP 404)."""
    def __init__(self, message: str = "Resource not found", details: Optional[Any] = None):
        super().__init__(
            message=message,
            status_code=status.HTTP_404_NOT_FOUND,
            error_code="NOT_FOUND",
            details=details,
        )


class BadRequestError(AppException):
    """Raised for malformed or semantically invalid requests (HTTP 400)."""
    def __init__(self, message: str = "Bad request", details: Optional[Any] = None):
        super().__init__(
            message=message,
            status_code=status.HTTP_400_BAD_REQUEST,
            error_code="BAD_REQUEST",
            details=details,
        )


class ValidationAppError(AppException):
    """Raised when application-level validation fails (HTTP 422)."""
    def __init__(self, message: str = "Validation failed", details: Optional[Any] = None):
        super().__init__(
            message=message,
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            error_code="VALIDATION_ERROR",
            details=details,
        )


class ConflictError(AppException):
    """Raised when an operation conflicts with existing state (HTTP 409)."""
    def __init__(self, message: str = "Resource conflict", details: Optional[Any] = None):
        super().__init__(
            message=message,
            status_code=status.HTTP_409_CONFLICT,
            error_code="CONFLICT",
            details=details,
        )


class FileTooLargeError(AppException):
    """Raised when an uploaded file exceeds the configured maximum size (HTTP 413)."""
    def __init__(self, message: str = "File exceeds maximum permitted size", details: Optional[Any] = None):
        super().__init__(
            message=message,
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            error_code="FILE_TOO_LARGE",
            details=details,
        )


# ── Exception Format Helper ───────────────────────────────────────────────────
def build_error_response(
    status_code: int,
    error_code: str,
    message: str,
    details: Optional[Any] = None,
) -> JSONResponse:
    """Constructs the standard error JSON response payload."""
    content = {
        "success": False,
        "error": {
          "code": error_code,
          "message": message,
          "details": details,
        },
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    return JSONResponse(status_code=status_code, content=content)


# ── Exception Handlers ────────────────────────────────────────────────────────
async def app_exception_handler(request: Request, exc: AppException) -> JSONResponse:
    """Handles all custom AppException subclasses."""
    logger.warning(
        f"Handled application exception on {request.method} {request.url.path}: "
        f"[{exc.error_code}] {exc.message}"
    )
    return build_error_response(
        status_code=exc.status_code,
        error_code=exc.error_code,
        message=exc.message,
        details=exc.details,
    )


async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    """
    Handles Pydantic request validation errors (HTTP 422).
    Transforms messy default Pydantic errors into clear field-by-field messages.
    """
    formatted_errors = []
    for err in exc.errors():
        field = " -> ".join(str(loc) for loc in err.get("loc", []))
        formatted_errors.append({
            "field": field,
            "message": err.get("msg", "Invalid value"),
            "type": err.get("type", "value_error"),
        })

    logger.info(
        f"Request validation failed on {request.method} {request.url.path}: "
        f"{len(formatted_errors)} issue(s) detected."
    )
    return build_error_response(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        error_code="VALIDATION_ERROR",
        message="Request data validation failed. Check your parameters or request body.",
        details=formatted_errors,
    )


async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    """Handles standard HTTP exceptions such as 404 (Route not found)."""
    error_code = "NOT_FOUND" if exc.status_code == status.HTTP_404_NOT_FOUND else "HTTP_ERROR"
    return build_error_response(
        status_code=exc.status_code,
        error_code=error_code,
        message=str(exc.detail),
        details=None,
    )


async def global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """
    Catch-all handler for unexpected Python errors (HTTP 500).
    Logs the full traceback securely for debugging, but returns a sanitized,
    safe message to the API caller.
    """
    logger.exception(
        f"Unhandled server error on {request.method} {request.url.path}: {str(exc)}"
    )
    return build_error_response(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        error_code="INTERNAL_SERVER_ERROR",
        message="An unexpected server error occurred. Please contact the administrator.",
        details=None,
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Registers all centralized exception handlers onto the FastAPI application."""
    app.add_exception_handler(AppException, app_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(Exception, global_exception_handler)
