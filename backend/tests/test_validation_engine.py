"""
tests/test_validation_engine.py
───────────────────────────────
Unit tests for TransactionValidationEngine covering single/multiple transactions,
mixed statuses, warning non-escalation, zero double-counting, and EDI 850 line items.
"""
from datetime import datetime, timedelta, timezone

from app.parsers.edi_parser import EDIParser
from app.schemas.transaction import CommonTransaction
from app.validators.engine import TransactionValidationEngine, validation_engine


def make_tx(**overrides) -> CommonTransaction:
    base = {
        "transaction_id": "TXN-200",
        "sender_id": "BUYER_1",
        "receiver_id": "SUPPLIER_1",
        "transaction_date": "2026-11-29",
        "product_id": "SKU-100",
        "quantity": 10,
        "source_location": "Row 2",
    }
    base.update(overrides)
    return CommonTransaction(**base)


def test_single_valid_transaction():
    res = validation_engine.validate_transaction(make_tx())
    assert res.status == "VALID"
    assert res.error_count == 0
    assert res.warning_count == 0
    assert res.issues == []


def test_warning_does_not_mark_transaction_invalid():
    tx = make_tx(sender_id="ACME", receiver_id="ACME")
    res = validation_engine.validate_transaction(tx)
    assert res.status == "WARNING"
    assert res.error_count == 0
    assert res.warning_count == 1
    assert res.issues[0].code == "SAME_SENDER_AND_RECEIVER"
    assert res.issues[0].severity == "WARNING"


def test_error_plus_warning_results_in_invalid_status():
    tx = make_tx(sender_id="ACME", receiver_id="ACME", quantity=-5)
    res = validation_engine.validate_transaction(tx)
    assert res.status == "INVALID"
    assert res.error_count == 1
    assert res.warning_count == 1


def test_multiple_valid_transactions():
    txs = [make_tx(transaction_id=f"TXN-{i}", source_location=f"Row {i}") for i in range(1, 4)]
    results, summary, run_status = validation_engine.validate_transactions(txs)

    assert run_status == "PASSED"
    assert len(results) == 3
    assert summary.total_transactions == 3
    assert summary.valid_transactions == 3
    assert summary.invalid_transactions == 0
    assert summary.warning_transactions == 0
    assert summary.total_errors == 0
    assert summary.total_warnings == 0


def test_multiple_invalid_transactions():
    txs = [
        make_tx(transaction_id="TXN-BAD-1", quantity=-10, source_location="Row 2"),
        make_tx(transaction_id="TXN-BAD-2", sender_id=None, product_id=None, source_location="Row 3"),
    ]
    results, summary, run_status = validation_engine.validate_transactions(txs)

    assert run_status == "FAILED"
    assert summary.total_transactions == 2
    assert summary.valid_transactions == 0
    assert summary.invalid_transactions == 2
    assert summary.warning_transactions == 0
    assert summary.total_errors == 3
    assert results[0].source_location == "Row 2"
    assert results[1].source_location == "Row 3"


def test_mixed_valid_warning_and_invalid_no_double_counting():
    far_future = (datetime.now(timezone.utc).date() + timedelta(days=500)).isoformat()
    txs = [
        make_tx(transaction_id="T-VALID"),
        make_tx(transaction_id="T-WARN", sender_id="SAME", receiver_id="SAME", transaction_date=far_future),
        make_tx(transaction_id="T-INVALID", quantity=0, receiver_id=None),
    ]
    results, summary, run_status = validation_engine.validate_transactions(txs)

    assert run_status == "FAILED"
    assert summary.total_transactions == 3
    assert summary.valid_transactions == 1
    assert summary.warning_transactions == 1
    assert summary.invalid_transactions == 1
    # Mutually exclusive counts must sum to total_transactions
    assert (
        summary.valid_transactions + summary.warning_transactions + summary.invalid_transactions
        == summary.total_transactions
    )
    assert summary.total_warnings == 2
    assert summary.total_errors == 2
    assert [r.status for r in results] == ["VALID", "WARNING", "INVALID"]


def test_warnings_only_run_status():
    txs = [
        make_tx(transaction_id="T-OK"),
        make_tx(transaction_id="T-WARN", sender_id="PARTNER", receiver_id="PARTNER"),
    ]
    _, summary, run_status = validation_engine.validate_transactions(txs)
    assert run_status == "WARNINGS"
    assert summary.valid_transactions == 1
    assert summary.warning_transactions == 1
    assert summary.invalid_transactions == 0


def test_edi_850_multiline_po1_preserves_line_details():
    edi_bytes = (
        b"ISA*00*          *00*          *ZZ*BUYERCO       *ZZ*SELLERCO      *261130*1200*U*00501*000000010*0*T*:~"
        b"GS*PO*BUYERCO*SELLERCO*20261130*1200*10*X*005010~"
        b"ST*850*0001~"
        b"BEG*00*SA*PO-MULTI-99**20261130~"
        b"PO1*1*50*EA*10.00**BP*SKU-VALID~"
        b"PO1*2*-5*EA*20.00**BP*SKU-NEG~"
        b"PO1*3*15*EA*5.00~"
        b"SE*6*0001~"
        b"GE*1*10~"
        b"IEA*1*000000010~"
    )
    parse_res = EDIParser().parse("multiline.edi", content_bytes=edi_bytes)
    assert len(parse_res.transactions) == 3

    results, summary, run_status = TransactionValidationEngine().validate_transactions(
        parse_res.transactions
    )
    assert run_status == "FAILED"
    assert summary.total_transactions == 3
    assert summary.valid_transactions == 1
    assert summary.invalid_transactions == 2
    assert results[0].status == "VALID"
    assert results[0].source_location == "PO1 line 1"
    assert results[1].status == "INVALID"
    assert results[1].source_location == "PO1 line 2"
    assert results[1].issues[0].code == "QUANTITY_MUST_BE_POSITIVE"
    assert results[1].transaction.raw_data["po_line_number"] == "2"
    assert results[2].status == "INVALID"
    assert results[2].source_location == "PO1 line 3"
    assert results[2].issues[0].code == "PRODUCT_ID_REQUIRED"
