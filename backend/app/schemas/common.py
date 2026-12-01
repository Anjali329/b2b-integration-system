"""
app/schemas/common.py
─────────────────────
Shared Pydantic schemas for request/response serialization across all endpoints.
"""
from datetime import datetime, timezone
from typing import Any, Generic, List, Optional, TypeVar
from pydantic import BaseModel, Field

T = TypeVar("T")


class HealthResponse(BaseModel):
    """Schema returned by health-check endpoints."""
    status: str = Field(..., description="System operational status (e.g. 'healthy')")
    app: str = Field(..., description="Application name")
    version: str = Field(..., description="Application semantic version")
    environment: str = Field(..., description="Active runtime environment (development, production)")
    timestamp: str = Field(..., description="UTC ISO 8601 timestamp of the response")


class DatabaseHealthResponse(BaseModel):
    """Schema returned by database health-check probe."""
    status: str = Field(..., description="Overall health status: 'healthy' or 'degraded'")
    database: str = Field(..., description="Database connection state: 'connected' or 'disconnected'")
    error: Optional[str] = Field(None, description="Diagnostic error message if disconnected")
    timestamp: str = Field(..., description="UTC ISO 8601 timestamp")


class ErrorDetail(BaseModel):
    """Detailed error object returned within ErrorResponse."""
    code: str = Field(..., description="Machine-readable error identifier")
    message: str = Field(..., description="Human-readable explanation of the error")
    details: Optional[Any] = Field(None, description="Additional context or validation failure list")


class ErrorResponse(BaseModel):
    """Consistent envelope returned for all API error responses."""
    success: bool = Field(False, description="Always false for error responses")
    error: ErrorDetail
    timestamp: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(),
        description="UTC timestamp of the error",
    )


class StandardResponse(BaseModel, Generic[T]):
    """Consistent envelope for successful API responses."""
    success: bool = Field(True, description="Always true for successful responses")
    data: T
    timestamp: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(),
        description="UTC timestamp of the response",
    )
