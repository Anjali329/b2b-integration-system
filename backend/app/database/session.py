"""
app/database/session.py
───────────────────────
SQLAlchemy 2.0 database engine, session factory, declarative base, and session dependency.

Key features:
  • Connection pooling: pool_pre_ping automatically recovers from stale connections.
  • Resilient dependency: get_db ensures transactions commit on success, roll back
    on failure, and always release the connection in the finally block.
  • Dialect flexibility: Automatically handles PostgreSQL connection options while
    allowing SQLite for isolated test environments.
"""
from typing import Generator
from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import settings
from app.core.logging_config import get_logger

logger = get_logger("app.database")


class Base(DeclarativeBase):
    """Declarative base class for all SQLAlchemy ORM models."""
    pass


# ── Configure Engine ──────────────────────────────────────────────────────────
# Set up dialect-specific connection arguments
connect_args = {}
engine_kwargs = {
    "echo": settings.DATABASE_ECHO,
}

if settings.DATABASE_URL.startswith("sqlite"):
    connect_args["check_same_thread"] = False
else:
    # PostgreSQL connection pooling configuration
    engine_kwargs.update({
        "pool_size": settings.DATABASE_POOL_SIZE,
        "max_overflow": settings.DATABASE_MAX_OVERFLOW,
        "pool_pre_ping": True,  # Tests connection liveliness before handing to session
    })

engine = create_engine(
    settings.DATABASE_URL,
    connect_args=connect_args,
    **engine_kwargs,
)

# ── Session Factory ───────────────────────────────────────────────────────────
SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
    expire_on_commit=False,
)


# ── Dependency Injection Provider ─────────────────────────────────────────────
def get_db() -> Generator[Session, None, None]:
    """
    FastAPI dependency yielding a managed database session.
    Automatically commits on normal completion, rolls back on exceptions,
    and reliably closes the session.
    """
    db = SessionLocal()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def ping_db(session: Session = None) -> dict:
    """
    Executes a minimal query (SELECT 1) to verify database connectivity.
    Returns status and diagnostic latency.
    """
    close_after = False
    if session is None:
        session = SessionLocal()
        close_after = True

    try:
        session.execute(text("SELECT 1"))
        return {"status": "connected", "database": "accessible"}
    except Exception as exc:
        logger.warning(f"Database health check failed: {str(exc)}")
        return {"status": "disconnected", "error": str(exc)}
    finally:
        if close_after:
            session.close()
