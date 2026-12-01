"""
app/main.py
───────────
FastAPI application entry point for the EDI/XML Transaction Validator.

Key architectural responsibilities:
  • Application Lifespan: Handles graceful startup and shutdown events with logging.
  • Centralized Logging: Sets up standard logging with sensitive data sanitization.
  • Centralized Error Handling: Enforces a consistent error response envelope.
  • CORS Middleware: Authorizes connections from allowed frontend origins.
  • Request Tracing & Timing Middleware: Tracks request processing duration.
  • Versioned Routing: Mounts /api/v1 as well as backward-compatible /api/health.
"""
import time
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.core.config import settings
from app.core.logging_config import setup_logging, get_logger
from app.core.exceptions import register_exception_handlers
from app.api.v1 import api_v1_router
from app.api.routes.health import router as health_router
from app.api.routes.files import router as files_router
from app.api.routes.duplicates import router as duplicates_router
from app.api.routes.troubleshooting import router as troubleshooting_router
from app.api.routes.history import router as history_router
from app.api.routes.reports import router as reports_router

# ── Initialize Logging ────────────────────────────────────────────────────────
setup_logging(settings.LOG_LEVEL)
logger = get_logger("app.main")


# ── Application Lifespan (Startup & Shutdown) ─────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """
    Manages application startup and shutdown lifecycle events.
    Replaces deprecated @app.on_event decorators.
    """
    # ── Startup Logic ──
    logger.info("=" * 60)
    logger.info(f"Starting {settings.APP_NAME} v{settings.APP_VERSION}")
    logger.info(f"Environment: {settings.ENVIRONMENT} | Debug: {settings.DEBUG}")
    logger.info(f"Allowed CORS Origins: {settings.ALLOWED_ORIGINS}")
    logger.info(f"API v1 Base: {settings.API_V1_STR}")
    logger.info("=" * 60)

    yield  # Application is running and serving requests

    # ── Shutdown Logic ──
    logger.info("Shutting down application cleanly. Releasing resources...")


# ── Create FastAPI App Instance ───────────────────────────────────────────────
app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description=(
        "Real-time EDI (X12) and XML transaction validator with "
        "troubleshooting, error classification, and reporting."
    ),
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

# ── Register Centralized Exception Handlers ───────────────────────────────────
register_exception_handlers(app)


# ── Request Timing & Access Logging Middleware ────────────────────────────────
@app.middleware("http")
async def log_requests(request: Request, call_next):
    """
    Measures request duration and logs incoming HTTP requests and response status.
    """
    start_time = time.perf_counter()
    response = await call_next(request)
    duration_ms = (time.perf_counter() - start_time) * 1000.0

    # Log request summary (excluding health check from spamming)
    if not request.url.path.endswith("/health"):
        logger.info(
            f"{request.method} {request.url.path} - "
            f"Status: {response.status_code} - "
            f"Duration: {duration_ms:.2f}ms"
        )
    return response


# ── Configure CORS ────────────────────────────────────────────────────────────
# Explicitly parses allowed origins from environment settings
allowed_origins = (
    settings.ALLOWED_ORIGINS
    if isinstance(settings.ALLOWED_ORIGINS, list)
    else [settings.ALLOWED_ORIGINS]
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Mount API Routers ─────────────────────────────────────────────────────────
# 1. Versioned API: /api/v1/* (e.g. /api/v1/health, /api/v1/system/*, /api/v1/files/*)
app.include_router(api_v1_router, prefix=settings.API_V1_STR)

# 2. Phase 1 & Direct Route Compatibility: /api/health, /api/files/*, /api/duplicates, /api/troubleshooting, /api/history, /api/reports
app.include_router(health_router, prefix="/api")
app.include_router(files_router, prefix="/api/files")
app.include_router(duplicates_router, prefix="/api/duplicates")
app.include_router(troubleshooting_router, prefix="/api/troubleshooting")
app.include_router(history_router, prefix="/api/history")
app.include_router(reports_router, prefix="/api/reports")


# ── Root Welcome Endpoint ─────────────────────────────────────────────────────
@app.get("/", tags=["Root"], include_in_schema=False)
def root():
    """Root redirect payload pointing developers to documentation and health probes."""
    return {
        "app": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "environment": settings.ENVIRONMENT,
        "docs": "/docs",
        "health": "/api/health",
        "api_v1": f"{settings.API_V1_STR}/health",
    }
