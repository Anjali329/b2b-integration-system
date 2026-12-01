"""
app/models/uploaded_file.py
───────────────────────────
SQLAlchemy ORM model representing uploaded EDI/XML source files.
Tracks file storage metadata, SHA-256 fingerprint, and processing lifecycle.
"""
from datetime import datetime, timezone
from typing import TYPE_CHECKING, List
from sqlalchemy import BigInteger, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.session import Base

if TYPE_CHECKING:
    from app.models.transaction import Transaction
    from app.models.validation_run import ValidationRun


class UploadedFile(Base):
    """Stores metadata for every physical or stream-uploaded EDI/XML file."""
    __tablename__ = "uploaded_files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    stored_filename: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)
    file_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)  # SHA-256
    file_format: Mapped[str] = mapped_column(String(10), nullable=False)  # 'EDI', 'XML'
    file_size: Mapped[int] = mapped_column(BigInteger, nullable=False)  # In bytes
    storage_path: Mapped[str] = mapped_column(String(500), nullable=False)
    upload_status: Mapped[str] = mapped_column(String(20), nullable=False, default="PENDING")  # PENDING, STORED, FAILED
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    # ── Relationships ──
    transactions: Mapped[List["Transaction"]] = relationship(
        "Transaction",
        back_populates="uploaded_file",
        cascade="all, delete-orphan",
        order_by="Transaction.id",
    )
    validation_runs: Mapped[List["ValidationRun"]] = relationship(
        "ValidationRun",
        back_populates="uploaded_file",
        cascade="all, delete-orphan",
        order_by="ValidationRun.run_number",
    )

    def __repr__(self) -> str:
        return (
            f"<UploadedFile(id={self.id}, name='{self.original_filename}', "
            f"format='{self.file_format}', status='{self.upload_status}')>"
        )
