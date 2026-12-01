"""
app/api/routes/health.py
────────────────────────
Health check route controllers.
Uses HealthService for business logic and Pydantic schemas for output validation.
"""
from fastapi import APIRouter
from app.schemas.common import DatabaseHealthResponse, HealthResponse
from app.services.health_service import health_service

router = APIRouter(tags=["Health"])


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="System Health & Liveness Probe",
    description="Returns application health status, version, and server timestamp.",
)
def get_health() -> HealthResponse:
    """Invokes the health service to return verified system metrics."""
    return health_service.get_health_status()


@router.get(
    "/health/db",
    response_model=DatabaseHealthResponse,
    summary="Database Connectivity & Readiness Probe",
    description="Executes a SELECT 1 ping against the database to confirm operational readiness.",
)
def get_db_health() -> DatabaseHealthResponse:
    """Invokes the health service to test database connectivity."""
    return health_service.get_database_health()
