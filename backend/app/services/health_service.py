"""
app/services/health_service.py
──────────────────────────────
Business logic for system health and database readiness checks.
Keeps route handlers thin and purely responsible for HTTP serialization.
"""
from datetime import datetime, timezone
from sqlalchemy.orm import Session

from app.core.config import settings
from app.database.session import ping_db
from app.schemas.common import DatabaseHealthResponse, HealthResponse


class HealthService:
    """Service handling health and readiness computations."""

    @staticmethod
    def get_health_status() -> HealthResponse:
        """Gathers system liveness metrics and returns a validated HealthResponse schema."""
        return HealthResponse(
            status="healthy",
            app=settings.APP_NAME,
            version=settings.APP_VERSION,
            environment=settings.ENVIRONMENT,
            timestamp=datetime.now(timezone.utc).isoformat(),
        )

    @staticmethod
    def get_database_health(db: Session = None) -> DatabaseHealthResponse:
        """Pings the database and returns a validated DatabaseHealthResponse."""
        result = ping_db(session=db)
        is_connected = result.get("status") == "connected"
        return DatabaseHealthResponse(
            status="healthy" if is_connected else "degraded",
            database="connected" if is_connected else "disconnected",
            error=result.get("error"),
            timestamp=datetime.now(timezone.utc).isoformat(),
        )


# Singleton instance
health_service = HealthService()
