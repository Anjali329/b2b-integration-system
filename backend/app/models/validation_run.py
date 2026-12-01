"""
app/models/validation_run.py
────────────────────────────
SQLAlchemy ORM model representing an immutable execution of validation rules on a file.

Important rule:
  Every revalidation generates a new ValidationRun row. Historical runs are NEVER
  overwritten, providing a complete audit trail of troubleshooting progress.
"""
from datetime import datetime, timezone
from typing import TYPE_CHECKING, List, Optional
from sqlalchemy import DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.session import Base

if TYPE_CHECKING:
    from app.models.uploaded_file import UploadedFile
    from app.models.validation_error import ValidationError
    from app.models.duplicate_record import DuplicateRecord


class ValidationRun(Base):
    """Stores metrics and summary results for an individual validation pass."""
    __tablename__ = "validation_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    uploaded_file_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("uploaded_files.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    run_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    validation_status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="RUNNING",
        index=True,
    )  # RUNNING, PASSED, FAILED, WARNINGS
    total_transactions: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    valid_transactions: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    invalid_transactions: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    warning_transactions: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_errors: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    # ── Relationships ──
    uploaded_file: Mapped["UploadedFile"] = relationship(
        "UploadedFile",
        back_populates="validation_runs",
    )
    validation_errors: Mapped[List["ValidationError"]] = relationship(
        "ValidationError",
        back_populates="validation_run",
        cascade="all, delete-orphan",
        order_by="ValidationError.id",
    )
    duplicate_records: Mapped[List["DuplicateRecord"]] = relationship(
        "DuplicateRecord",
        back_populates="validation_run",
        cascade="all, delete-orphan",
        order_by="DuplicateRecord.id",
    )

    def __repr__(self) -> str:
        return (
            f"<ValidationRun(id={self.id}, file_id={self.uploaded_file_id}, "
            f"run_no={self.run_number}, status='{self.validation_status}', errors={self.total_errors})>"
        )
