"""
app/schemas/reports.py
──────────────────────
Pydantic schemas for Phase 10 Reports and Transaction History APIs:
  • File processing history (with honest upload, parsing, validation, and duplicate states)
  • Transaction history & detailed partner-scoped transaction inspection
  • Read-only Validation Reports (preserving all historical ValidationRuns)
  • Duplicate transaction history across files
  • Processing summary reports
"""
from datetime import datetime
from decimal import Decimal
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field

from app.schemas.duplicate import DuplicateRecordItem
from app.schemas.validation import PersistedValidationErrorSchema


class PaginationMeta(BaseModel):
    """Standard pagination metadata for historical list endpoints."""

    total: int = Field(..., ge=0)
    page: int = Field(..., ge=1)
    page_size: int = Field(..., ge=1)
    total_pages: int = Field(..., ge=0)


# ── 1. File Processing History ────────────────────────────────────────────────
class FileHistoryItem(BaseModel):
    """Historical view of an uploaded file separating upload, parsing, validation, and duplicate status."""

    file_id: int
    original_filename: str
    stored_filename: str
    file_format: str
    file_size: int
    file_hash: str
    uploaded_at: datetime

    # Distinct honest statuses (never conflated into a single status)
    upload_status: str = Field(..., description="Persisted upload status (STORED, PENDING, FAILED)")
    parsing_status: str = Field(
        default="NOT_TRACKED",
        description="Honest parsing state: NOT_TRACKED because stateless /parse is not persisted separately",
    )
    latest_validation_status: str = Field(
        ...,
        description="Latest ValidationRun status (PASSED, FAILED, WARNINGS) or NOT_VALIDATED",
    )
    duplicate_status: str = Field(
        ...,
        description="DUPLICATES_FOUND, NO_DUPLICATES, or NOT_EVALUATED",
    )

    # Counts & latest run references (all historical runs remain preserved)
    extracted_transaction_count: int = Field(0, ge=0)
    validation_run_count: int = Field(0, ge=0)
    latest_validation_run_id: Optional[int] = None
    latest_run_number: Optional[int] = None
    latest_validated_at: Optional[datetime] = None
    valid_transaction_count: int = Field(0, ge=0)
    invalid_transaction_count: int = Field(0, ge=0)
    warning_transaction_count: int = Field(0, ge=0)
    total_validation_errors: int = Field(0, ge=0)
    duplicate_count: int = Field(0, ge=0)


class FileHistoryResponse(BaseModel):
    """Paginated response for file processing history."""

    pagination: PaginationMeta
    items: List[FileHistoryItem] = Field(default_factory=list)


# ── 2. Transaction History ────────────────────────────────────────────────────
class TransactionHistoryItem(BaseModel):
    """Historical summary row for a persisted Transaction preserving partner identity."""

    transaction_record_id: int
    transaction_id: str
    transaction_type: str
    sender_id: Optional[str] = None
    receiver_id: Optional[str] = None
    transaction_date: Optional[datetime] = None
    product_id: Optional[str] = None
    quantity: Optional[Decimal] = None

    # Source file metadata
    file_id: int
    original_filename: str
    file_format: str
    uploaded_at: datetime
    created_at: datetime

    # Validation & Duplicate status derived from persisted records
    validation_status: str = Field(..., description="Transaction validation outcome (VALID, INVALID, WARNING, PENDING)")
    error_count: int = Field(0, ge=0)
    warning_count: int = Field(0, ge=0)
    duplicate_status: Literal["UNIQUE", "DUPLICATE", "ORIGINAL_WITH_DUPLICATES"] = "UNIQUE"
    duplicate_types: List[str] = Field(default_factory=list)


class TransactionHistoryDetailResponse(BaseModel):
    """Detailed historical view of a single persisted Transaction record."""

    transaction: TransactionHistoryItem
    raw_data: Optional[Dict[str, Any]] = None
    latest_validation_run_id: Optional[int] = None
    latest_run_number: Optional[int] = None
    validation_issues: List[PersistedValidationErrorSchema] = Field(default_factory=list)
    duplicate_records: List[DuplicateRecordItem] = Field(default_factory=list)


class TransactionHistoryResponse(BaseModel):
    """Paginated response for historical transaction browsing and search."""

    pagination: PaginationMeta
    items: List[TransactionHistoryItem] = Field(default_factory=list)


# ── 3. Validation Reports ─────────────────────────────────────────────────────
class ValidationRunOverview(BaseModel):
    """Concise historical snapshot of an individual ValidationRun."""

    validation_run_id: int
    run_number: int
    validation_status: str
    started_at: datetime
    completed_at: Optional[datetime] = None
    total_transactions: int
    valid_transactions: int
    invalid_transactions: int
    warning_transactions: int
    total_errors: int

    model_config = ConfigDict(from_attributes=True)


class LabelCount(BaseModel):
    """Aggregated frequency bucket for error codes, severities, or categories."""

    label: str
    count: int = Field(..., ge=0)


class ValidationReportResponse(BaseModel):
    """Read-only validation report derived strictly from persisted ValidationRun/ValidationError rows."""

    scope: Literal["FILE", "VALIDATION_RUN"]
    file_id: int
    original_filename: str
    file_format: str
    validation_run_id: Optional[int] = None
    run_number: Optional[int] = None
    is_latest_run: Optional[bool] = None
    validation_status: str = Field(
        ...,
        description="PASSED, FAILED, WARNINGS, or NOT_VALIDATED when no run exists",
    )
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None

    # Distinct transaction counts vs. validation issue counts
    total_transactions: int = Field(0, ge=0)
    valid_transactions: int = Field(0, ge=0)
    invalid_transactions: int = Field(0, ge=0)
    warning_transactions: int = Field(0, ge=0)
    total_errors: int = Field(0, ge=0)
    total_warnings: int = Field(0, ge=0)

    # Distributions derived via GROUP BY queries
    by_error_code: List[LabelCount] = Field(default_factory=list)
    by_severity: List[LabelCount] = Field(default_factory=list)
    by_category: List[LabelCount] = Field(default_factory=list)

    # Preserved historical ValidationRuns for the parent file
    total_validation_runs: int = Field(0, ge=0)
    run_history: List[ValidationRunOverview] = Field(default_factory=list)


# ── 4. Duplicate History ──────────────────────────────────────────────────────
class DuplicateHistoryItem(BaseModel):
    """Enriched historical duplicate record with file names and partner context."""

    id: int
    validation_run_id: int
    duplicate_type: str
    original_transaction_id: str
    duplicate_transaction_id: str
    original_transaction_record_id: Optional[int] = None
    duplicate_transaction_record_id: Optional[int] = None
    original_file_id: Optional[int] = None
    duplicate_file_id: Optional[int] = None
    original_filename: Optional[str] = None
    duplicate_filename: Optional[str] = None
    sender_id: Optional[str] = None
    receiver_id: Optional[str] = None
    original_source_location: Optional[str] = None
    source_location: Optional[str] = None
    details: Optional[str] = None
    detected_at: datetime


class DuplicateHistoryResponse(BaseModel):
    """Paginated response for duplicate transaction history."""

    pagination: PaginationMeta
    items: List[DuplicateHistoryItem] = Field(default_factory=list)


# ── 5. Processing Summary Report ──────────────────────────────────────────────
class ProcessingSummaryResponse(BaseModel):
    """Aggregated read-only processing summary across system scope or single file."""

    scope: Literal["SYSTEM", "FILE"]
    file_id: Optional[int] = None
    start_date_utc: Optional[datetime] = None
    end_date_utc: Optional[datetime] = None

    # Distinct status breakdowns (never conflated)
    total_files: int = Field(0, ge=0)
    validated_files: int = Field(0, ge=0)
    unvalidated_files: int = Field(0, ge=0)
    file_validation_breakdown: Dict[str, int] = Field(default_factory=dict)

    # Transaction outcomes
    total_transactions: int = Field(0, ge=0)
    valid_transactions: int = Field(0, ge=0)
    invalid_transactions: int = Field(0, ge=0)
    warning_transactions: int = Field(0, ge=0)
    duplicate_transactions: int = Field(0, ge=0)

    # Validation run & issue totals (based on latest run per file in scope)
    total_validation_runs: int = Field(0, ge=0)
    total_validation_errors: int = Field(0, ge=0)
    total_validation_warnings: int = Field(0, ge=0)
    within_file_duplicates: int = Field(0, ge=0)
    cross_file_duplicates: int = Field(0, ge=0)

    latest_upload_at: Optional[datetime] = None
    latest_validation_at: Optional[datetime] = None
