"""
app/dependencies/common.py
──────────────────────────
Centralized dependency injection providers for FastAPI routes.

FastAPI uses `Depends()` to inject request-scoped dependencies.
Placing them in this module allows reuse across all route controllers.
"""
import uuid
from typing import Optional
from fastapi import Header, Query, Request


def get_request_id(x_request_id: Optional[str] = Header(None)) -> str:
    """
    Dependency that extracts an incoming 'X-Request-ID' header or generates
    a unique UUID4 for request tracing across logs and services.
    """
    return x_request_id or str(uuid.uuid4())


class PaginationParams:
    """Reusable dependency for paginated endpoints in later phases."""
    def __init__(
        self,
        page: int = Query(1, ge=1, description="Page number starting at 1"),
        page_size: int = Query(20, ge=1, le=100, description="Items per page (max 100)"),
    ):
        self.page = page
        self.page_size = page_size
        self.offset = (page - 1) * page_size


def get_client_info(request: Request) -> dict:
    """Dependency that extracts client IP and user-agent for audit trails."""
    return {
        "client_ip": request.client.host if request.client else "unknown",
        "user_agent": request.headers.get("user-agent", "unknown"),
    }
