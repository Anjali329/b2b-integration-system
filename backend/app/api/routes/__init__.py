"""app/api/routes package initialization."""
from app.api.routes.health import router as health_router
from app.api.routes.system import router as system_router
from app.api.routes.files import router as files_router
from app.api.routes.duplicates import router as duplicates_router
from app.api.routes.troubleshooting import router as troubleshooting_router
from app.api.routes.history import router as history_router
from app.api.routes.reports import router as reports_router

__all__ = [
    "health_router",
    "system_router",
    "files_router",
    "duplicates_router",
    "troubleshooting_router",
    "history_router",
    "reports_router",
]
