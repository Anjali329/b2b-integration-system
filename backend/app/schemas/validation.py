"""
app/schemas/validation.py
─────────────────────────
Pydantic schemas for Phase 7 Transaction Validation Engine results, issues,
summaries, and persisted validation run history.
"""
from datetime import datetime
from typing import List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field

from app.schemas.duplicate import DuplicateDetectionSummary, DuplicateRecordItem
from app.schemas.transaction import (
    CommonTransaction,
    ParsingErrorDetail,
    ParsingWarningDetail,
)

ValidationSeverity = Literal["ERROR", "WARNING"]
TransactionValidationStatus = Literal["VALID", "INVALID", "WARNING"]
RunValidationStatus = Literal["PASSED", "FAILED", "WARNINGS"]


class ValidationIssue(BaseModel):
    """Represents a single business-rule error or warning for a transaction."""

    code: str = Field(..., description="Stable rule identifier (e.g. QUANTITY_MUST_BE_POSITIVE)")
    field_name: Optional[str] = Field(None, description="Canonical transaction field name")
    message: str = Field(..., description="Clear human-readable explanation of the validation issue")
    severity: ValidationSeverity = Field(..., description="Issue severity: ERROR or WARNING")
    error_category: str = Field(
        default="BUSINESS_RULE",
        description="Classification category stored in validation_errors",
    )
    source_location: Optional[str] = Field(
        None,
        description="Original file location preserved from the parser (e.g. 'Row 2', 'PO1 line 1')",
    )
    transaction_id: Optional[str] = Field(
        None,
        description="Transaction identifier if available",
    )
    actual_value: Optional[str] = Field(None, description="Observed field value")
    expected_value: Optional[str] = Field(None, description="Expected value or constraint")
    suggested_resolution: Optional[str] = Field(
        None,
        description="Actionable guidance for resolving the issue",
    )


class TransactionValidationResult(BaseModel):
    """Validation outcome for a single normalized CommonTransaction."""

    transaction_id: Optional[str] = Field(None, description="Transaction identifier")
    status: TransactionValidationStatus = Field(
        ...,
        description="Transaction validation outcome: VALID, INVALID, or WARNING",
    )
    source_location: Optional[str] = Field(
        None,
        description="Location marker preserved from the source file",
    )
    error_count: int = Field(0, description="Number of ERROR-severity issues")
    warning_count: int = Field(0, description="Number of WARNING-severity issues")
    issues: List[ValidationIssue] = Field(default_factory=list, description="All issues detected")
    transaction: CommonTransaction = Field(..., description="Original normalized CommonTransaction")


class ValidationSummary(BaseModel):
    """Aggregated counts across all transactions evaluated in a validation pass."""

    total_transactions: int = Field(..., ge=0)
    valid_transactions: int = Field(..., ge=0)
    invalid_transactions: int = Field(..., ge=0)
    warning_transactions: int = Field(..., ge=0)
    total_errors: int = Field(..., ge=0)
    total_warnings: int = Field(..., ge=0)


class FileValidationResponse(BaseModel):
    """Response returned when validating an uploaded transaction file."""

    validation_run_id: int = Field(..., description="Database ID of the recorded validation run")
    run_number: int = Field(..., description="Sequential run number for this uploaded file")
    file_id: int = Field(..., description="Uploaded file database ID")
    file_format: str = Field(..., description="Detected file format (XML, CSV, JSON, EDI, TXT)")
    validation_status: RunValidationStatus = Field(
        ...,
        description="Overall run status: PASSED, FAILED, or WARNINGS",
    )
    started_at: datetime
    completed_at: datetime
    summary: ValidationSummary
    results: List[TransactionValidationResult] = Field(default_factory=list)
    parsing_errors: List[ParsingErrorDetail] = Field(
        default_factory=list,
        description="Non-fatal parsing errors if file parsed with PARTIAL status",
    )
    parsing_warnings: List[ParsingWarningDetail] = Field(
        default_factory=list,
        description="Parsing warnings emitted prior to business validation",
    )
    duplicate_summary: Optional[DuplicateDetectionSummary] = Field(
        default=None,
        description="Phase 8 duplicate transaction examination counts for this file",
    )
    duplicates: List[DuplicateRecordItem] = Field(
        default_factory=list,
        description="Duplicate transaction occurrences detected within or across files",
    )


class PersistedValidationErrorSchema(BaseModel):
    """Serialized representation of a ValidationError ORM row."""

    id: int
    transaction_id: Optional[str] = None
    error_code: str
    error_category: str
    severity: str
    field_name: Optional[str] = None
    actual_value: Optional[str] = None
    expected_value: Optional[str] = None
    source_location: Optional[str] = None
    description: str
    suggested_resolution: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ValidationRunHistoryItem(BaseModel):
    """Serialized representation of a persisted ValidationRun with its issues."""

    id: int
    uploaded_file_id: int
    run_number: int
    started_at: datetime
    completed_at: Optional[datetime] = None
    validation_status: str
    total_transactions: int
    valid_transactions: int
    invalid_transactions: int
    warning_transactions: int
    total_errors: int
    validation_errors: List[PersistedValidationErrorSchema] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


class FileValidationHistoryResponse(BaseModel):
    """Response listing all historical validation runs for an uploaded file."""

    file_id: int
    total_runs: int
    runs: List[ValidationRunHistoryItem] = Field(default_factory=list)
