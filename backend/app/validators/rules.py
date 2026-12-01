"""
app/validators/rules.py
───────────────────────
Modular business validation rules operating on normalized CommonTransaction data.

Design principles:
  • Format-agnostic: Rules inspect only CommonTransaction attributes so XML, CSV,
    JSON, and ANSI X12 EDI 850 share identical validation behavior.
  • Mandatory vs. Warning distinction:
      - Mandatory checks emit severity="ERROR" and make a transaction INVALID.
      - Justified advisory checks emit severity="WARNING" without failing validity.
  • Status vocabulary note:
      Phases 1–6 do not define a restricted vocabulary of allowed transaction
      status strings (parsers default to "ACTIVE" while the DB column defaults
      to "PENDING"). Per specification, status is NOT validated against an
      invented hardcoded list.
"""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import math
import re
from typing import Callable, List, Optional, Tuple

from app.schemas.transaction import CommonTransaction
from app.schemas.validation import ValidationIssue

ValidationRuleFn = Callable[[CommonTransaction], List[ValidationIssue]]

# Accepted date patterns for transaction_date validation
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_COMPACT_DATE_RE = re.compile(r"^\d{8}$")


def parse_transaction_date_value(raw_value: Optional[str]) -> Tuple[Optional[date], Optional[str]]:
    """
    Parses a normalized transaction_date string into a calendar date.

    Accepted formats:
      - YYYY-MM-DD
      - Full ISO 8601 datetime (e.g. 2026-11-29T12:00:00Z or 2026-11-29 12:00:00)
      - YYYYMMDD (8-digit compact date)

    Returns (parsed_date, error_reason).
    """
    if raw_value is None:
        return None, "Transaction date is missing."

    cleaned = str(raw_value).strip()
    if not cleaned:
        return None, "Transaction date is empty."

    if _ISO_DATE_RE.match(cleaned):
        try:
            return date.fromisoformat(cleaned), None
        except ValueError:
            return None, f"'{cleaned}' is not a valid calendar date."

    if _COMPACT_DATE_RE.match(cleaned):
        try:
            return datetime.strptime(cleaned, "%Y%m%d").date(), None
        except ValueError:
            return None, f"'{cleaned}' is not a valid calendar date."

    # Accept standard ISO 8601 timestamps (with optional Z or timezone offset)
    iso_candidate = cleaned[:-1] + "+00:00" if cleaned.endswith("Z") else cleaned
    if "T" in iso_candidate or " " in iso_candidate:
        try:
            return datetime.fromisoformat(iso_candidate).date(), None
        except ValueError:
            pass

    return (
        None,
        f"Unrecognized date format '{cleaned}'. Expected YYYY-MM-DD, ISO 8601 datetime, or YYYYMMDD.",
    )


def _make_issue(
    tx: CommonTransaction,
    *,
    code: str,
    field_name: str,
    message: str,
    severity: str = "ERROR",
    actual_value: Optional[str] = None,
    expected_value: Optional[str] = None,
    suggested_resolution: Optional[str] = None,
) -> ValidationIssue:
    """Helper constructing a ValidationIssue with shared transaction context."""
    tx_id = str(tx.transaction_id).strip() if tx.transaction_id is not None else None
    return ValidationIssue(
        code=code,
        field_name=field_name,
        message=message,
        severity=severity,  # type: ignore[arg-type]
        error_category="BUSINESS_RULE",
        source_location=tx.source_location,
        transaction_id=tx_id or None,
        actual_value=actual_value,
        expected_value=expected_value,
        suggested_resolution=suggested_resolution,
    )


# ── Rule A: Transaction ID Validation (Mandatory) ─────────────────────────────
def validate_transaction_id(tx: CommonTransaction) -> List[ValidationIssue]:
    """Ensures transaction_id is present and not blank/whitespace."""
    raw_id = tx.transaction_id
    if raw_id is None or not isinstance(raw_id, str) or not raw_id.strip():
        return [
            _make_issue(
                tx,
                code="TRANSACTION_ID_REQUIRED",
                field_name="transaction_id",
                message="Transaction ID is required and cannot be empty or whitespace.",
                severity="ERROR",
                actual_value=repr(raw_id) if raw_id is not None else None,
                expected_value="Non-empty string identifier",
                suggested_resolution="Provide a valid non-empty transaction_id (e.g., PO number or transaction ID).",
            )
        ]
    return []


# ── Rule B: Sender ID Validation (Mandatory) ──────────────────────────────────
def validate_sender_id(tx: CommonTransaction) -> List[ValidationIssue]:
    """Ensures sender_id is present and non-empty."""
    if tx.sender_id is None or not str(tx.sender_id).strip():
        return [
            _make_issue(
                tx,
                code="SENDER_ID_REQUIRED",
                field_name="sender_id",
                message="Sender ID is required and cannot be empty.",
                severity="ERROR",
                actual_value=str(tx.sender_id) if tx.sender_id is not None else None,
                expected_value="Non-empty sender partner identifier",
                suggested_resolution="Specify the trading partner sender_id in the source transaction.",
            )
        ]
    return []


# ── Rule C: Receiver ID Validation (Mandatory) ────────────────────────────────
def validate_receiver_id(tx: CommonTransaction) -> List[ValidationIssue]:
    """Ensures receiver_id is present and non-empty."""
    if tx.receiver_id is None or not str(tx.receiver_id).strip():
        return [
            _make_issue(
                tx,
                code="RECEIVER_ID_REQUIRED",
                field_name="receiver_id",
                message="Receiver ID is required and cannot be empty.",
                severity="ERROR",
                actual_value=str(tx.receiver_id) if tx.receiver_id is not None else None,
                expected_value="Non-empty receiver partner identifier",
                suggested_resolution="Specify the trading partner receiver_id in the source transaction.",
            )
        ]
    return []


# ── Rule D: Transaction Date Validation (Mandatory + Future Warning) ──────────
def validate_transaction_date(tx: CommonTransaction) -> List[ValidationIssue]:
    """
    Ensures transaction_date is present, follows an accepted date format,
    and represents a valid calendar date.
    """
    if tx.transaction_date is None or not str(tx.transaction_date).strip():
        return [
            _make_issue(
                tx,
                code="TRANSACTION_DATE_REQUIRED",
                field_name="transaction_date",
                message="Transaction date is required and cannot be empty.",
                severity="ERROR",
                actual_value=str(tx.transaction_date) if tx.transaction_date is not None else None,
                expected_value="Valid date in YYYY-MM-DD format",
                suggested_resolution="Provide a valid transaction_date (YYYY-MM-DD).",
            )
        ]

    parsed_date, err_reason = parse_transaction_date_value(tx.transaction_date)
    if err_reason or parsed_date is None:
        return [
            _make_issue(
                tx,
                code="INVALID_TRANSACTION_DATE",
                field_name="transaction_date",
                message=f"Invalid transaction date: {err_reason}",
                severity="ERROR",
                actual_value=str(tx.transaction_date),
                expected_value="Valid calendar date (YYYY-MM-DD)",
                suggested_resolution="Correct the transaction_date to a valid calendar date in YYYY-MM-DD format.",
            )
        ]

    # Justified advisory warning for far-future dates (> 365 days ahead)
    today_utc = datetime.now(timezone.utc).date()
    if parsed_date > today_utc + timedelta(days=365):
        return [
            _make_issue(
                tx,
                code="FUTURE_TRANSACTION_DATE",
                field_name="transaction_date",
                message=(
                    f"Transaction date '{parsed_date.isoformat()}' is more than one year in the future."
                ),
                severity="WARNING",
                actual_value=parsed_date.isoformat(),
                expected_value=f"Date on or before {(today_utc + timedelta(days=365)).isoformat()}",
                suggested_resolution="Verify the transaction year is not a typographical error.",
            )
        ]

    return []


# ── Rule E: Product ID Validation (Mandatory) ─────────────────────────────────
def validate_product_id(tx: CommonTransaction) -> List[ValidationIssue]:
    """Ensures product_id is present and non-empty."""
    if tx.product_id is None or not str(tx.product_id).strip():
        return [
            _make_issue(
                tx,
                code="PRODUCT_ID_REQUIRED",
                field_name="product_id",
                message="Product ID is required and cannot be empty.",
                severity="ERROR",
                actual_value=str(tx.product_id) if tx.product_id is not None else None,
                expected_value="Non-empty product or SKU identifier",
                suggested_resolution="Provide a valid product_id / SKU for the transaction line item.",
            )
        ]
    return []


# ── Rule F: Quantity Validation (Mandatory) ───────────────────────────────────
def validate_quantity(tx: CommonTransaction) -> List[ValidationIssue]:
    """
    Ensures quantity is present, numeric (not bool/NaN/Inf/string),
    and strictly greater than zero.
    """
    qty = tx.quantity
    if qty is None:
        return [
            _make_issue(
                tx,
                code="QUANTITY_REQUIRED",
                field_name="quantity",
                message="Quantity is required and cannot be null.",
                severity="ERROR",
                actual_value=None,
                expected_value="Numeric value > 0",
                suggested_resolution="Provide a positive numeric quantity greater than zero.",
            )
        ]

    # Reject booleans explicitly because bool subclasses int in Python
    if isinstance(qty, bool):
        return [
            _make_issue(
                tx,
                code="QUANTITY_NOT_NUMERIC",
                field_name="quantity",
                message=f"Quantity must be a numeric value, got boolean '{qty}'.",
                severity="ERROR",
                actual_value=str(qty),
                expected_value="Numeric value > 0",
                suggested_resolution="Replace boolean quantity with a valid positive number.",
            )
        ]

    numeric_qty: Optional[Decimal] = None
    if isinstance(qty, Decimal):
        if not qty.is_finite():
            return [
                _make_issue(
                    tx,
                    code="QUANTITY_NOT_NUMERIC",
                    field_name="quantity",
                    message=f"Quantity '{qty}' is not a finite number.",
                    severity="ERROR",
                    actual_value=str(qty),
                    expected_value="Finite numeric value > 0",
                    suggested_resolution="Provide a finite positive numeric quantity.",
                )
            ]
        numeric_qty = qty
    elif isinstance(qty, (int, float)):
        if isinstance(qty, float) and (math.isnan(qty) or math.isinf(qty)):
            return [
                _make_issue(
                    tx,
                    code="QUANTITY_NOT_NUMERIC",
                    field_name="quantity",
                    message=f"Quantity '{qty}' is not a finite number.",
                    severity="ERROR",
                    actual_value=str(qty),
                    expected_value="Finite numeric value > 0",
                    suggested_resolution="Provide a finite positive numeric quantity.",
                )
            ]
        numeric_qty = Decimal(str(qty))
    else:
        # Handle unvalidated non-numeric objects (e.g., via CommonTransaction.model_construct)
        try:
            numeric_qty = Decimal(str(qty).strip())
            if not numeric_qty.is_finite():
                raise InvalidOperation("Non-finite decimal")
        except (InvalidOperation, ValueError):
            return [
                _make_issue(
                    tx,
                    code="QUANTITY_NOT_NUMERIC",
                    field_name="quantity",
                    message=f"Quantity must be numeric, got '{qty}'.",
                    severity="ERROR",
                    actual_value=str(qty),
                    expected_value="Numeric value > 0",
                    suggested_resolution="Provide a valid numeric quantity greater than zero.",
                )
            ]

    if numeric_qty <= 0:
        detail = "zero" if numeric_qty == 0 else f"negative ({numeric_qty})"
        return [
            _make_issue(
                tx,
                code="QUANTITY_MUST_BE_POSITIVE",
                field_name="quantity",
                message=f"Quantity must be greater than zero; received {detail}.",
                severity="ERROR",
                actual_value=str(qty),
                expected_value="> 0",
                suggested_resolution="Update quantity to a positive value greater than zero.",
            )
        ]

    return []


# ── Rule H: Consistency & Advisory Validation (Warning) ───────────────────────
def validate_business_consistency(tx: CommonTransaction) -> List[ValidationIssue]:
    """
    Checks justified cross-field consistency anomalies that do not inherently
    render a transaction invalid.

    Note on Status (Rule G):
      No fixed status vocabulary is defined in the project's Phase 1–6 specs or
      parsers, so status values are intentionally not constrained here.
    """
    issues: List[ValidationIssue] = []

    if tx.sender_id and tx.receiver_id:
        sender_norm = str(tx.sender_id).strip().upper()
        receiver_norm = str(tx.receiver_id).strip().upper()
        if sender_norm and sender_norm == receiver_norm:
            issues.append(
                _make_issue(
                    tx,
                    code="SAME_SENDER_AND_RECEIVER",
                    field_name="receiver_id",
                    message=(
                        f"Sender ID and Receiver ID are identical ('{str(tx.sender_id).strip()}'). "
                        "Verify this self-directed transaction is intentional."
                    ),
                    severity="WARNING",
                    actual_value=str(tx.receiver_id).strip(),
                    expected_value="Distinct sender_id and receiver_id",
                    suggested_resolution="Confirm trading partner IDs are not mapped to the same entity.",
                )
            )

    return issues


DEFAULT_VALIDATION_RULES: List[ValidationRuleFn] = [
    validate_transaction_id,
    validate_sender_id,
    validate_receiver_id,
    validate_transaction_date,
    validate_product_id,
    validate_quantity,
    validate_business_consistency,
]
