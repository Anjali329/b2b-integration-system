"""app/api/routes package initialization."""
from app.api.routes.health import router as health_router
from app.api.routes.system import router as system_router
from app.api.routes.files import router as files_router
from app.api.routes.duplicates import router as duplicates_router
from app.api.routes.troubleshooting import router as troubleshooting_router

__all__ = [
    "health_router",
    "system_router",
    "files_router",
    "duplicates_router",
    "troubleshooting_router",
]
