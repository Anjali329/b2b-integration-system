"""
app/schemas/troubleshooting.py
──────────────────────────────
Pydantic schemas for Phase 9 Transaction Troubleshooting Engine guidance,
duplicate context, rule catalog listings, and API responses.
"""
from datetime import datetime
from typing import List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field

TroubleshootingClassification = Literal["ERROR", "WARNING", "DUPLICATE"]
TroubleshootingStatus = Literal["HEALTHY", "ISSUES_FOUND", "NOT_VALIDATED"]
RuleMatchStatus = Literal["MATCHED", "FALLBACK"]


class DuplicateTroubleshootingContext(BaseModel):
    """Relational context attached to duplicate-transaction troubleshooting items."""

    duplicate_record_id: Optional[int] = None
    duplicate_type: str = Field(..., description="Actual Phase 8 duplicate type: WITHIN_FILE or CROSS_FILE")
    role_in_issue: Literal["ORIGINAL", "DUPLICATE", "BOTH"] = Field(
        default="DUPLICATE",
        description="Whether the inspected file/transaction is the ORIGINAL or DUPLICATE side",
    )
    original_transaction_id: str
    duplicate_transaction_id: str
    original_transaction_record_id: Optional[int] = None
    duplicate_transaction_record_id: Optional[int] = None
    original_file_id: Optional[int] = None
    duplicate_file_id: Optional[int] = None
    original_source_location: Optional[str] = None
    duplicate_source_location: Optional[str] = None
    identity_key_fields: List[str] = Field(
        default_factory=lambda: ["sender_id", "receiver_id", "transaction_id"],
        description="Normalized composite fields used by Phase 8 duplicate detection",
    )
    sender_id: Optional[str] = None
    receiver_id: Optional[str] = None
    detected_at: Optional[datetime] = None


class TroubleshootingGuidanceItem(BaseModel):
    """Actionable troubleshooting entry derived from a validation error or duplicate record."""

    error_code: str = Field(..., description="Validation error code or duplicate type (WITHIN_FILE/CROSS_FILE)")
    error_title: str = Field(..., description="Short human-readable title of the issue")
    classification: TroubleshootingClassification = Field(
        ...,
        description="Preserved separate classification: ERROR, WARNING, or DUPLICATE",
    )
    severity: str = Field(..., description="Original severity (ERROR, WARNING, or DUPLICATE)")
    field_name: Optional[str] = Field(None, description="Affected transaction field if applicable")
    actual_value: Optional[str] = Field(None, description="Observed value from source data")
    expected_value: Optional[str] = Field(None, description="Expected format or constraint")
    original_description: Optional[str] = Field(
        None,
        description="Original message recorded by validation or duplicate detection",
    )
    human_explanation: str = Field(..., description="Plain-language explanation of what went wrong")
    possible_causes: List[str] = Field(
        default_factory=list,
        description="Plausible reasons why this issue may have occurred (never presented as confirmed root cause)",
    )
    what_to_check: List[str] = Field(
        default_factory=list,
        description="Specific fields, segments, or history items the user should inspect",
    )
    recommended_actions: List[str] = Field(
        default_factory=list,
        description="Concrete corrective steps the user can take",
    )
    source_location: Optional[str] = Field(None, description="Location marker in source file")
    transaction_id: Optional[str] = Field(None, description="Business transaction identifier")
    rule_match_status: RuleMatchStatus = Field(
        ...,
        description="MATCHED when found in the rule catalog; FALLBACK for unknown codes",
    )
    duplicate_context: Optional[DuplicateTroubleshootingContext] = Field(
        default=None,
        description="Detailed context populated when classification is DUPLICATE",
    )


class TroubleshootingSummary(BaseModel):
    """Aggregated troubleshooting counts keeping ERROR, WARNING, and DUPLICATE separate."""

    total_items: int = Field(0, ge=0)
    error_count: int = Field(0, ge=0)
    warning_count: int = Field(0, ge=0)
    duplicate_count: int = Field(0, ge=0)
    matched_rule_count: int = Field(0, ge=0)
    fallback_count: int = Field(0, ge=0)


class FileTroubleshootingResponse(BaseModel):
    """Troubleshooting report for an uploaded file or a specific validation run."""

    file_id: int
    original_filename: Optional[str] = None
    file_format: Optional[str] = None
    validation_run_id: Optional[int] = None
    run_number: Optional[int] = None
    troubleshooting_status: TroubleshootingStatus = Field(
        ...,
        description="HEALTHY, ISSUES_FOUND, or NOT_VALIDATED",
    )
    message: Optional[str] = None
    summary: TroubleshootingSummary = Field(default_factory=TroubleshootingSummary)
    items: List[TroubleshootingGuidanceItem] = Field(default_factory=list)


class TransactionTroubleshootingResponse(BaseModel):
    """Troubleshooting report focused on a single persisted Transaction database row."""

    transaction_record_id: int
    file_id: int
    transaction_id: str
    transaction_type: str
    sender_id: Optional[str] = None
    receiver_id: Optional[str] = None
    validation_run_id: Optional[int] = None
    run_number: Optional[int] = None
    troubleshooting_status: TroubleshootingStatus
    message: Optional[str] = None
    summary: TroubleshootingSummary = Field(default_factory=TroubleshootingSummary)
    items: List[TroubleshootingGuidanceItem] = Field(default_factory=list)


class TroubleshootingRuleCatalogItem(BaseModel):
    """Public metadata for a registered deterministic troubleshooting rule."""

    code: str
    title: str
    classification: TroubleshootingClassification
    human_explanation: str
    possible_causes: List[str]
    what_to_check: List[str]
    recommended_actions: List[str]

    model_config = ConfigDict(from_attributes=True)


class TroubleshootingCatalogResponse(BaseModel):
    """Response listing all supported deterministic troubleshooting rules."""

    total_rules: int = Field(..., ge=0)
    rules: List[TroubleshootingRuleCatalogItem] = Field(default_factory=list)
