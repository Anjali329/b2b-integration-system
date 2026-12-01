"""
app/schemas/transaction.py
──────────────────────────
Common normalized transaction schema and parsing result envelopes.

All parsers (XML, CSV, JSON, and future EDI in Phase 6) must produce
instances of CommonTransaction, ensuring a single consistent data contract
for the Phase 7 validation engine and troubleshooting modules.
"""
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional, Union
from pydantic import BaseModel, ConfigDict, Field, field_validator


class CommonTransaction(BaseModel):
    """
    Normalized internal transaction structure.
    Represents an atomic business transaction extracted from any supported file format.
    """
    transaction_id: str = Field(..., description="Unique business identifier of the transaction (e.g. TXN1001)")
    sender_id: Optional[str] = Field(None, description="Sender organization/partner identifier")
    receiver_id: Optional[str] = Field(None, description="Receiver organization/partner identifier")
    transaction_date: Optional[str] = Field(None, description="Transaction date in YYYY-MM-DD or ISO 8601 string format")
    product_id: Optional[str] = Field(None, description="Product / service / item identifier")
    quantity: Optional[Union[int, float, Decimal]] = Field(None, description="Numeric transaction quantity")
    status: Optional[str] = Field("ACTIVE", description="Transaction status (e.g. ACTIVE, PENDING, COMPLETED)")

    # Metadata tracking source location within the original file
    source_location: Optional[str] = Field(
        None,
        description="Location marker in the source file (e.g. 'Row 2', 'Transaction[0]', 'Line 15')",
    )
    raw_data: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Preserved raw key-value mapping from original file for audit and troubleshooting",
    )

    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
    )

    @field_validator("quantity", mode="before")
    @classmethod
    def validate_quantity(cls, v: Any) -> Optional[Union[int, float, Decimal]]:
        """Safely normalizes numeric quantities while rejecting non-numeric values."""
        if v is None or v == "":
            return None
        if isinstance(v, (int, float, Decimal)):
            return v
        # Attempt conversion from string
        if isinstance(v, str):
            v_clean = v.strip()
            if not v_clean:
                return None
            try:
                if "." in v_clean:
                    return float(v_clean)
                return int(v_clean)
            except ValueError:
                raise ValueError(f"Quantity must be a valid number, got '{v}'")
        return v


class ParsingErrorDetail(BaseModel):
    """Structured parsing error detailing syntax, structure, or data conversion problems."""
    code: str = Field(..., description="Machine-readable error code (e.g. MALFORMED_XML, MISSING_REQUIRED_COLUMNS)")
    message: str = Field(..., description="Human-readable explanation of the parsing error")
    source_location: Optional[str] = Field(None, description="Source file location where the error occurred")
    field_name: Optional[str] = Field(None, description="Name of the affected field if applicable")


class ParsingWarningDetail(BaseModel):
    """Structured parsing warning detailing non-fatal anomalies (e.g. unexpected extra fields)."""
    code: str = Field(..., description="Machine-readable warning code (e.g. DUPLICATE_HEADER, UNMAPPED_COLUMN)")
    message: str = Field(..., description="Human-readable explanation of the warning")
    source_location: Optional[str] = Field(None, description="Source file location where warning occurred")
    field_name: Optional[str] = Field(None, description="Name of the affected field if applicable")


class ParseFileResponse(BaseModel):
    """Consistent API response envelope returned when parsing an uploaded transaction file."""
    file_id: int = Field(..., description="Unique database identifier of the source uploaded file")
    file_format: str = Field(..., description="File format processed (XML, CSV, JSON)")
    status: str = Field(..., description="Parsing outcome status: SUCCESS, PARTIAL, or FAILED")
    total_transactions: int = Field(..., description="Number of successfully extracted normalized transactions")
    transactions: List[CommonTransaction] = Field(default_factory=list, description="Extracted common transactions")
    errors: List[ParsingErrorDetail] = Field(default_factory=list, description="List of parsing errors encountered")
    warnings: List[ParsingWarningDetail] = Field(default_factory=list, description="List of parsing warnings encountered")
