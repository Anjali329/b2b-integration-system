"""
app/models/transaction.py
─────────────────────────
SQLAlchemy ORM model representing individual B2B transactions parsed from a file.
Supports X12 EDI transaction sets (837, 835, 850, 856, etc.) and XML messages.

Note:
  Global uniqueness on transaction_id is intentionally NOT enforced so that
  duplicate transactions can be stored and flagged by duplicate detection rules.
"""
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Optional
from decimal import Decimal
from sqlalchemy import (
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    JSON,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.session import Base

if TYPE_CHECKING:
    from app.models.uploaded_file import UploadedFile


class Transaction(Base):
    """
    Represents an atomic B2B transaction extracted from an EDI or XML file.
    Preserves raw data in JSON/JSONB format for audit and troubleshooting.
    """
    __tablename__ = "transactions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    uploaded_file_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("uploaded_files.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Non-unique index allows duplicates to exist for detection
    transaction_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    # Normalized uppercase/trimmed key for fast indexed cross-file duplicate lookup
    normalized_transaction_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, index=True)
    transaction_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)  # e.g., '850', '837P', 'ORDER'
    sender_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, index=True)
    receiver_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, index=True)
    transaction_date: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    product_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, index=True)
    quantity: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 4), nullable=True)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="PENDING", index=True)
    # Uses native JSONB on PostgreSQL; standard JSON on SQLite
    raw_data: Mapped[Optional[Any]] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    # ── Relationships ──
    uploaded_file: Mapped["UploadedFile"] = relationship(
        "UploadedFile",
        back_populates="transactions",
    )

    def __repr__(self) -> str:
        return (
            f"<Transaction(id={self.id}, tx_id='{self.transaction_id}', "
            f"type='{self.transaction_type}', status='{self.status}')>"
        )
