"""
app/models/duplicate_record.py
──────────────────────────────
SQLAlchemy ORM model tracking duplicate transactions flagged during validation.

Supports both WITHIN_FILE and CROSS_FILE duplicate detection while preserving
traceability to the original and duplicate Transaction and UploadedFile rows.
"""
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Optional
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.session import Base

if TYPE_CHECKING:
    from app.models.transaction import Transaction
    from app.models.uploaded_file import UploadedFile
    from app.models.validation_run import ValidationRun


class DuplicateRecord(Base):
    """Stores traceability pairs when duplicate transactions are detected."""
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
    )  # WITHIN_FILE, CROSS_FILE (also supports legacy TRANSACTION_ID_COLLISION etc.)

    # Exact relational traceability columns added in Phase 8
    original_transaction_record_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("transactions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    duplicate_transaction_record_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("transactions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    original_file_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("uploaded_files.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    duplicate_file_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("uploaded_files.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    original_source_location: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    source_location: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    details: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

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
    original_transaction: Mapped[Optional["Transaction"]] = relationship(
        "Transaction",
        foreign_keys=[original_transaction_record_id],
    )
    duplicate_transaction: Mapped[Optional["Transaction"]] = relationship(
        "Transaction",
        foreign_keys=[duplicate_transaction_record_id],
    )
    original_file: Mapped[Optional["UploadedFile"]] = relationship(
        "UploadedFile",
        foreign_keys=[original_file_id],
    )
    duplicate_file: Mapped[Optional["UploadedFile"]] = relationship(
        "UploadedFile",
        foreign_keys=[duplicate_file_id],
    )

    def __repr__(self) -> str:
        return (
            f"<DuplicateRecord(id={self.id}, orig='{self.original_transaction_id}', "
            f"dup='{self.duplicate_transaction_id}', type='{self.duplicate_type}')>"
        )
