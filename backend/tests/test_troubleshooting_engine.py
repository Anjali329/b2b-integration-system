"""
tests/test_troubleshooting_engine.py
────────────────────────────────────
Unit tests for Phase 9 TroubleshootingEngine and deterministic rule catalog.
"""
from datetime import datetime, timezone

from app.models.duplicate_record import DuplicateRecord
from app.models.transaction import Transaction
from app.models.validation_error import ValidationError
from app.troubleshooting.catalog import TROUBLESHOOTING_CATALOG, list_catalog_entries
from app.troubleshooting.engine import troubleshooting_engine


def _make_error(
    code: str = "QUANTITY_MUST_BE_POSITIVE",
    severity: str = "ERROR",
    field_name: str | None = "quantity",
    actual_value: str | None = "-50",
    expected_value: str | None = "> 0",
    source_location: str | None = "Row 2",
    transaction_id: str | None = "TXN-100",
    description: str = "Quantity must be greater than zero; received negative (-50).",
    suggested_resolution: str | None = "Update quantity to a positive value greater than zero.",
) -> ValidationError:
    return ValidationError(
        validation_run_id=1,
        transaction_id=transaction_id,
        error_code=code,
        error_category="BUSINESS_RULE",
        severity=severity,
        field_name=field_name,
        actual_value=actual_value,
        expected_value=expected_value,
        source_location=source_location,
        description=description,
        suggested_resolution=suggested_resolution,
    )


def test_all_phase7_rule_codes_and_phase8_duplicate_types_exist_in_catalog():
    expected_codes = {
        "TRANSACTION_ID_REQUIRED",
        "SENDER_ID_REQUIRED",
        "RECEIVER_ID_REQUIRED",
        "TRANSACTION_DATE_REQUIRED",
        "INVALID_TRANSACTION_DATE",
        "FUTURE_TRANSACTION_DATE",
        "PRODUCT_ID_REQUIRED",
        "QUANTITY_REQUIRED",
        "QUANTITY_NOT_NUMERIC",
        "QUANTITY_MUST_BE_POSITIVE",
        "SAME_SENDER_AND_RECEIVER",
        "WITHIN_FILE",
        "CROSS_FILE",
    }
    assert expected_codes.issubset(set(TROUBLESHOOTING_CATALOG.keys()))
    assert len(list_catalog_entries()) == len(expected_codes)


def test_known_validation_error_returns_explanation_causes_and_actions():
    err = _make_error()
    item = troubleshooting_engine.diagnose_validation_error(err)

    assert item.error_code == "QUANTITY_MUST_BE_POSITIVE"
    assert item.classification == "ERROR"
    assert item.severity == "ERROR"
    assert item.rule_match_status == "MATCHED"
    assert "greater than zero" in item.human_explanation.lower()
    assert len(item.possible_causes) >= 2
    assert len(item.what_to_check) >= 1
    assert len(item.recommended_actions) >= 2
    assert item.actual_value == "-50"
    assert item.expected_value == "> 0"
    assert item.source_location == "Row 2"


def test_warning_preserves_warning_severity_and_classification():
    warn = _make_error(
        code="SAME_SENDER_AND_RECEIVER",
        severity="WARNING",
        field_name="receiver_id",
        actual_value="ACME",
        expected_value="Distinct sender_id and receiver_id",
        description="Sender ID and Receiver ID are identical ('ACME').",
        suggested_resolution=None,
    )
    item = troubleshooting_engine.diagnose_validation_error(warn)
    assert item.classification == "WARNING"
    assert item.severity == "WARNING"
    assert item.rule_match_status == "MATCHED"
    assert "same partner identifier" in item.human_explanation.lower()


def test_duplicate_within_file_and_cross_file_guidance():
    tx_orig = Transaction(
        id=11,
        uploaded_file_id=1,
        transaction_id="TXN-DUP",
        transaction_type="CSV",
        sender_id="BUYER_A",
        receiver_id="SUPPLIER_1",
        status="VALID",
    )
    tx_dup = Transaction(
        id=22,
        uploaded_file_id=2,
        transaction_id="TXN-DUP",
        transaction_type="CSV",
        sender_id="BUYER_A",
        receiver_id="SUPPLIER_1",
        status="VALID",
    )
    dup_cross = DuplicateRecord(
        id=5,
        validation_run_id=2,
        original_transaction_id="TXN-DUP",
        duplicate_transaction_id="TXN-DUP",
        duplicate_type="CROSS_FILE",
        original_transaction_record_id=11,
        duplicate_transaction_record_id=22,
        original_file_id=1,
        duplicate_file_id=2,
        source_location="Row 2",
        details="Transaction 'TXN-DUP' already exists in uploaded file ID 1.",
        detected_at=datetime.now(timezone.utc),
    )

    # View from duplicate file perspective
    item_dup = troubleshooting_engine.diagnose_duplicate_record(
        dup_cross,
        focus_file_id=2,
        partner_lookup={11: tx_orig, 22: tx_dup},
    )
    assert item_dup.error_code == "CROSS_FILE"
    assert item_dup.classification == "DUPLICATE"
    assert item_dup.severity == "DUPLICATE"
    assert item_dup.rule_match_status == "MATCHED"
    assert item_dup.duplicate_context is not None
    assert item_dup.duplicate_context.role_in_issue == "DUPLICATE"
    assert item_dup.duplicate_context.original_file_id == 1
    assert item_dup.duplicate_context.duplicate_file_id == 2
    assert item_dup.duplicate_context.sender_id == "BUYER_A"
    assert item_dup.duplicate_context.receiver_id == "SUPPLIER_1"
    assert item_dup.duplicate_context.identity_key_fields == [
        "sender_id",
        "receiver_id",
        "transaction_id",
    ]

    # View from original file perspective
    item_orig = troubleshooting_engine.diagnose_duplicate_record(
        dup_cross,
        focus_file_id=1,
        partner_lookup={11: tx_orig, 22: tx_dup},
    )
    assert item_orig.duplicate_context is not None
    assert item_orig.duplicate_context.role_in_issue == "ORIGINAL"
    assert "ORIGINAL occurrence" in item_orig.human_explanation


def test_unsupported_error_code_handled_gracefully_with_fallback():
    unknown = _make_error(
        code="CUSTOM_PARTNER_RULE_XYZ",
        description="Custom partner check failed.",
        suggested_resolution=None,
    )
    item = troubleshooting_engine.diagnose_validation_error(unknown)
    assert item.rule_match_status == "FALLBACK"
    assert item.classification == "ERROR"
    assert item.error_title == "Custom Partner Rule Xyz"
    assert "CUSTOM_PARTNER_RULE_XYZ" in item.human_explanation
    assert len(item.recommended_actions) >= 1


def test_missing_validation_metadata_handled_safely():
    sparse = ValidationError(
        validation_run_id=1,
        transaction_id=None,
        error_code="UNMAPPED_CODE",
        error_category="BUSINESS_RULE",
        severity="ERROR",
        field_name=None,
        actual_value=None,
        expected_value=None,
        source_location=None,
        description="",
        suggested_resolution=None,
    )
    item = troubleshooting_engine.diagnose_validation_error(sparse)
    assert item.rule_match_status == "FALLBACK"
    assert item.human_explanation
    assert len(item.possible_causes) >= 1
    assert len(item.recommended_actions) >= 1


def test_multiple_errors_warnings_and_duplicates_preserve_separate_counts():
    errs = [
        _make_error(code="QUANTITY_MUST_BE_POSITIVE", severity="ERROR"),
        _make_error(code="SENDER_ID_REQUIRED", severity="ERROR", field_name="sender_id"),
        _make_error(code="SAME_SENDER_AND_RECEIVER", severity="WARNING", field_name="receiver_id"),
        _make_error(code="UNKNOWN_CODE", severity="ERROR"),
    ]
    dups = [
        DuplicateRecord(
            id=1,
            validation_run_id=1,
            original_transaction_id="TXN-100",
            duplicate_transaction_id="TXN-100",
            duplicate_type="WITHIN_FILE",
            original_transaction_record_id=1,
            duplicate_transaction_record_id=2,
            original_file_id=1,
            duplicate_file_id=1,
            original_source_location="Row 2",
            source_location="Row 3",
            details="Duplicate within file",
        )
    ]

    items, summary = troubleshooting_engine.build_guidance_and_summary(
        validation_errors=errs,
        duplicate_records=dups,
        focus_file_id=1,
    )
    assert len(items) == 5
    assert summary.total_items == 5
    assert summary.error_count == 3
    assert summary.warning_count == 1
    assert summary.duplicate_count == 1
    assert summary.matched_rule_count == 4
    assert summary.fallback_count == 1
