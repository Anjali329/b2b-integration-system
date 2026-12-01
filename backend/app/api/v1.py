"""
app/api/v1.py
─────────────
Root router for Version 1 (/api/v1) of the B2B Transaction Validator API.

Aggregates all modular route handlers (health, system, and in future phases:
transactions, validation, rules, partners, reports).
"""
from fastapi import APIRouter
from app.api.routes.health import router as health_router
from app.api.routes.system import router as system_router
from app.api.routes.files import router as files_router
from app.api.routes.duplicates import router as duplicates_router
from app.api.routes.troubleshooting import router as troubleshooting_router
from app.api.routes.history import router as history_router
from app.api.routes.reports import router as reports_router

api_v1_router = APIRouter()

# Include versioned sub-routers
api_v1_router.include_router(health_router)
api_v1_router.include_router(system_router)
api_v1_router.include_router(files_router, prefix="/files")
api_v1_router.include_router(duplicates_router, prefix="/duplicates")
api_v1_router.include_router(troubleshooting_router, prefix="/troubleshooting")
api_v1_router.include_router(history_router, prefix="/history")
api_v1_router.include_router(reports_router, prefix="/reports")
