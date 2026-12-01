"""
app/schemas/duplicate.py
────────────────────────
Pydantic schemas for Phase 8 Duplicate Transaction Detection results,
traceability records, and API responses.
"""
from datetime import datetime
from typing import List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field

DuplicateDetectionType = Literal["WITHIN_FILE", "CROSS_FILE"]


class DuplicateRecordItem(BaseModel):
    """Structured representation of a detected duplicate transaction occurrence."""

    id: Optional[int] = Field(None, description="Persisted DuplicateRecord database ID (if saved)")
    validation_run_id: Optional[int] = Field(None, description="Associated ValidationRun ID")
    duplicate_type: str = Field(
        ...,
        description="Detection scope: WITHIN_FILE or CROSS_FILE",
    )
    original_transaction_id: str = Field(..., description="Transaction ID of the original occurrence")
    duplicate_transaction_id: str = Field(..., description="Transaction ID of the duplicate occurrence")
    original_transaction_record_id: Optional[int] = Field(
        None,
        description="Database primary key (transactions.id) of the original transaction row",
    )
    duplicate_transaction_record_id: Optional[int] = Field(
        None,
        description="Database primary key (transactions.id) of the duplicate transaction row",
    )
    original_file_id: Optional[int] = Field(
        None,
        description="UploadedFile ID containing the original occurrence",
    )
    duplicate_file_id: Optional[int] = Field(
        None,
        description="UploadedFile ID containing the duplicate occurrence",
    )
    original_source_location: Optional[str] = Field(
        None,
        description="Source location of the original occurrence (e.g. 'Row 2', 'PO1 line 1')",
    )
    source_location: Optional[str] = Field(
        None,
        description="Source location of the duplicate occurrence",
    )
    details: Optional[str] = Field(
        None,
        description="Human-readable explanation of the duplicate detection match",
    )
    detected_at: Optional[datetime] = Field(None, description="UTC timestamp when duplicate was detected")

    model_config = ConfigDict(from_attributes=True)


class DuplicateDetectionSummary(BaseModel):
    """Summary counts for duplicate transaction examination of a file."""

    total_transactions_examined: int = Field(..., ge=0)
    unique_transactions: int = Field(..., ge=0)
    duplicate_transactions: int = Field(..., ge=0)
    within_file_duplicates: int = Field(..., ge=0)
    cross_file_duplicates: int = Field(..., ge=0)
    skipped_missing_id: int = Field(
        0,
        ge=0,
        description="Transactions skipped from duplicate key matching due to missing/empty ID",
    )


class FileDuplicateReportResponse(BaseModel):
    """API response returned for per-file duplicate detection retrieval."""

    file_id: int
    summary: DuplicateDetectionSummary
    duplicates: List[DuplicateRecordItem] = Field(default_factory=list)


class CrossFileDuplicatesResponse(BaseModel):
    """Paginated API response for listing duplicate records across uploaded files."""

    total: int = Field(..., ge=0)
    items: List[DuplicateRecordItem] = Field(default_factory=list)
