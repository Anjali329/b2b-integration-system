"""
tests/test_validation_rules.py
──────────────────────────────
Unit tests for Phase 7 modular transaction validation rules.
Covers positive, negative, warning, and edge-case rule behaviors.
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import pytest

from app.schemas.transaction import CommonTransaction
from app.validators.rules import (
    validate_business_consistency,
    validate_product_id,
    validate_quantity,
    validate_receiver_id,
    validate_sender_id,
    validate_transaction_date,
    validate_transaction_id,
)


def make_valid_tx(**overrides) -> CommonTransaction:
    """Helper producing a valid CommonTransaction with optional overrides."""
    data = {
        "transaction_id": "TXN-1001",
        "sender_id": "SENDER_CORP",
        "receiver_id": "RECEIVER_CORP",
        "transaction_date": "2026-11-29",
        "product_id": "SKU-500",
        "quantity": 25,
        "status": "ACTIVE",
        "source_location": "Row 2",
    }
    data.update(overrides)
    return CommonTransaction(**data)


# ── Positive Tests ────────────────────────────────────────────────────────────
def test_valid_transaction_passes_all_rules():
    tx = make_valid_tx()
    assert validate_transaction_id(tx) == []
    assert validate_sender_id(tx) == []
    assert validate_receiver_id(tx) == []
    assert validate_transaction_date(tx) == []
    assert validate_product_id(tx) == []
    assert validate_quantity(tx) == []
    assert validate_business_consistency(tx) == []


def test_valid_iso_datetime_and_decimal_quantity():
    tx = make_valid_tx(
        transaction_date="2026-11-29T14:30:00Z",
        quantity=Decimal("12.5"),
    )
    assert validate_transaction_date(tx) == []
    assert validate_quantity(tx) == []


def test_valid_leap_year_date():
    tx = make_valid_tx(transaction_date="2024-02-29")
    assert validate_transaction_date(tx) == []


def test_arbitrary_status_values_not_rejected_without_vocabulary():
    for status_val in ("ACTIVE", "PENDING", "CUSTOM_PARTNER_STATE", None, ""):
        tx = make_valid_tx(status=status_val)
        assert validate_business_consistency(tx) == []


# ── Negative Tests: Transaction ID ────────────────────────────────────────────
def test_missing_transaction_id_rejected():
    tx = CommonTransaction.model_construct(
        transaction_id=None,
        sender_id="S1",
        receiver_id="R1",
        transaction_date="2026-11-29",
        product_id="P1",
        quantity=10,
    )
    issues = validate_transaction_id(tx)
    assert len(issues) == 1
    assert issues[0].code == "TRANSACTION_ID_REQUIRED"
    assert issues[0].severity == "ERROR"
    assert issues[0].field_name == "transaction_id"


def test_empty_or_whitespace_transaction_id_rejected():
    for bad_id in ("", "   \t  "):
        tx = make_valid_tx(transaction_id=bad_id)
        issues = validate_transaction_id(tx)
        assert len(issues) == 1
        assert issues[0].code == "TRANSACTION_ID_REQUIRED"
        assert issues[0].severity == "ERROR"


# ── Negative Tests: Sender & Receiver ID ──────────────────────────────────────
def test_missing_or_blank_sender_id_rejected():
    for bad_sender in (None, "", "   "):
        tx = make_valid_tx(sender_id=bad_sender)
        issues = validate_sender_id(tx)
        assert len(issues) == 1
        assert issues[0].code == "SENDER_ID_REQUIRED"
        assert issues[0].severity == "ERROR"
        assert issues[0].field_name == "sender_id"


def test_missing_or_blank_receiver_id_rejected():
    for bad_receiver in (None, "", "   "):
        tx = make_valid_tx(receiver_id=bad_receiver)
        issues = validate_receiver_id(tx)
        assert len(issues) == 1
        assert issues[0].code == "RECEIVER_ID_REQUIRED"
        assert issues[0].severity == "ERROR"
        assert issues[0].field_name == "receiver_id"


# ── Negative Tests: Transaction Date ──────────────────────────────────────────
def test_missing_transaction_date_rejected():
    for bad_date in (None, "", "   "):
        tx = make_valid_tx(transaction_date=bad_date)
        issues = validate_transaction_date(tx)
        assert len(issues) == 1
        assert issues[0].code == "TRANSACTION_DATE_REQUIRED"
        assert issues[0].severity == "ERROR"
        assert issues[0].field_name == "transaction_date"


@pytest.mark.parametrize(
    "invalid_date",
    [
        "2026-02-30",      # Invalid calendar day
        "2025-02-29",      # Non-leap year Feb 29
        "2026-13-01",      # Invalid month
        "not-a-date",      # Non-date string
        "11/29/2026",      # Unsupported format
    ],
)
def test_invalid_calendar_or_format_date_rejected(invalid_date):
    tx = make_valid_tx(transaction_date=invalid_date)
    issues = validate_transaction_date(tx)
    assert len(issues) == 1
    assert issues[0].code == "INVALID_TRANSACTION_DATE"
    assert issues[0].severity == "ERROR"
    assert issues[0].field_name == "transaction_date"


# ── Negative Tests: Product ID ────────────────────────────────────────────────
def test_missing_or_blank_product_id_rejected():
    for bad_prod in (None, "", "  "):
        tx = make_valid_tx(product_id=bad_prod)
        issues = validate_product_id(tx)
        assert len(issues) == 1
        assert issues[0].code == "PRODUCT_ID_REQUIRED"
        assert issues[0].severity == "ERROR"
        assert issues[0].field_name == "product_id"


# ── Negative Tests: Quantity ──────────────────────────────────────────────────
def test_missing_quantity_rejected():
    tx = make_valid_tx(quantity=None)
    issues = validate_quantity(tx)
    assert len(issues) == 1
    assert issues[0].code == "QUANTITY_REQUIRED"
    assert issues[0].severity == "ERROR"


def test_zero_quantity_rejected():
    tx = make_valid_tx(quantity=0)
    issues = validate_quantity(tx)
    assert len(issues) == 1
    assert issues[0].code == "QUANTITY_MUST_BE_POSITIVE"
    assert issues[0].severity == "ERROR"
    assert "zero" in issues[0].message.lower()


def test_negative_quantity_rejected():
    tx = make_valid_tx(quantity=-50)
    issues = validate_quantity(tx)
    assert len(issues) == 1
    assert issues[0].code == "QUANTITY_MUST_BE_POSITIVE"
    assert issues[0].severity == "ERROR"
    assert "negative" in issues[0].message.lower()


def test_non_numeric_quantity_reaching_validator_rejected():
    tx_str = CommonTransaction.model_construct(
        transaction_id="TXN-BAD-QTY",
        sender_id="S1",
        receiver_id="R1",
        transaction_date="2026-11-29",
        product_id="P1",
        quantity="abc",
    )
    issues_str = validate_quantity(tx_str)
    assert len(issues_str) == 1
    assert issues_str[0].code == "QUANTITY_NOT_NUMERIC"
    assert issues_str[0].severity == "ERROR"

    tx_bool = CommonTransaction.model_construct(
        transaction_id="TXN-BOOL",
        sender_id="S1",
        receiver_id="R1",
        transaction_date="2026-11-29",
        product_id="P1",
        quantity=True,
    )
    issues_bool = validate_quantity(tx_bool)
    assert len(issues_bool) == 1
    assert issues_bool[0].code == "QUANTITY_NOT_NUMERIC"

    tx_nan = make_valid_tx(quantity=float("nan"))
    issues_nan = validate_quantity(tx_nan)
    assert len(issues_nan) == 1
    assert issues_nan[0].code == "QUANTITY_NOT_NUMERIC"


# ── Warning Tests ─────────────────────────────────────────────────────────────
def test_same_sender_and_receiver_emits_warning():
    tx = make_valid_tx(sender_id="PARTNER_X", receiver_id="partner_x")
    issues = validate_business_consistency(tx)
    assert len(issues) == 1
    assert issues[0].code == "SAME_SENDER_AND_RECEIVER"
    assert issues[0].severity == "WARNING"


def test_far_future_transaction_date_emits_warning():
    far_future = (datetime.now(timezone.utc).date() + timedelta(days=500)).isoformat()
    tx = make_valid_tx(transaction_date=far_future)
    issues = validate_transaction_date(tx)
    assert len(issues) == 1
    assert issues[0].code == "FUTURE_TRANSACTION_DATE"
    assert issues[0].severity == "WARNING"
