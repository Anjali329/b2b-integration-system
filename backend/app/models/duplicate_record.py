"""
app/models/duplicate_record.py
──────────────────────────────
SQLAlchemy ORM model tracking duplicate transactions flagged during validation.

Supports multiple duplicate detection strategies:
  • EXACT_HASH: Identical payload hash
  • TRANSACTION_ID_COLLISION: Repeated business identifier
  • SEMANTIC_MATCH: Matching sender, receiver, date, and amount
"""
from datetime import datetime, timezone
from typing import TYPE_CHECKING
from sqlalchemy import DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.session import Base

if TYPE_CHECKING:
    from app.models.validation_run import ValidationRun


class DuplicateRecord(Base):
    """Stores correlation pairs when duplicate transactions are detected."""
    __tablename__ = "duplicate_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    validation_run_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("validation_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    original_transaction_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    duplicate_transaction_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    duplicate_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        index=True,
    )  # EXACT_HASH, TRANSACTION_ID_COLLISION, SEMANTIC_MATCH
    detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    # ── Relationships ──
    validation_run: Mapped["ValidationRun"] = relationship(
        "ValidationRun",
        back_populates="duplicate_records",
    )

    def __repr__(self) -> str:
        return (
            f"<DuplicateRecord(id={self.id}, orig='{self.original_transaction_id}', "
            f"dup='{self.duplicate_transaction_id}', type='{self.duplicate_type}')>"
        )
