"""
app/api/health.py
─────────────────
Backward-compatibility proxy for Phase 1 router imports.
Routes are implemented modularly in app/api/routes/health.py.
"""
from app.api.routes.health import router, get_health as health_check

__all__ = ["router", "health_check"]
