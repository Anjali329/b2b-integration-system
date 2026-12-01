"""
app/models/validation_error.py
──────────────────────────────
SQLAlchemy ORM model capturing discrete errors, warnings, and syntax discrepancies
detected during a validation run.
"""
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Optional
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.session import Base

if TYPE_CHECKING:
    from app.models.validation_run import ValidationRun


class ValidationError(Base):
    """
    Detailed error or warning encountered in a transaction or file segment.
    Provides actionable guidance via suggested_resolution for troubleshooting.
    """
    __tablename__ = "validation_errors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    validation_run_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("validation_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    transaction_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, index=True)
    error_code: Mapped[str] = mapped_column(String(50), nullable=False, index=True)  # e.g. 'ERR_SEG_MISSING'
    error_category: Mapped[str] = mapped_column(String(50), nullable=False, index=True)  # SYNTAX, SCHEMA, BUSINESS_RULE
    severity: Mapped[str] = mapped_column(String(20), nullable=False, default="ERROR", index=True)  # FATAL, ERROR, WARNING, INFO
    field_name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    actual_value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    expected_value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    source_location: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)  # e.g., 'Segment CLM, Element 2'
    description: Mapped[str] = mapped_column(Text, nullable=False)
    suggested_resolution: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    # ── Relationships ──
    validation_run: Mapped["ValidationRun"] = relationship(
        "ValidationRun",
        back_populates="validation_errors",
    )

    def __repr__(self) -> str:
        return (
            f"<ValidationError(id={self.id}, code='{self.error_code}', "
            f"severity='{self.severity}', tx='{self.transaction_id}')>"
        )
