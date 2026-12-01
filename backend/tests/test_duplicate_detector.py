"""
tests/test_duplicate_detector.py
────────────────────────────────
Unit tests for Phase 8 DuplicateDetector (within-file, normalization,
partner-scoped composite identity, missing/empty IDs, and EDI 850 multi-ST vs PO1 lines).
"""
from app.parsers.edi_parser import EDIParser
from app.schemas.transaction import CommonTransaction
from app.validators.duplicate_detector import (
    DuplicateDetector,
    build_transaction_identity,
    duplicate_detector,
)


def make_tx(
    tx_id="TXN001",
    sender_id="BUYER_A",
    receiver_id="SUPPLIER_1",
    source_location="Row 2",
    raw_data=None,
) -> CommonTransaction:
    return CommonTransaction.model_construct(
        transaction_id=tx_id,
        sender_id=sender_id,
        receiver_id=receiver_id,
        transaction_date="2026-12-01",
        product_id="PROD101",
        quantity=10,
        status="ACTIVE",
        source_location=source_location,
        raw_data=raw_data,
    )


def test_unique_transactions_produce_zero_duplicates():
    txs = [
        make_tx("TXN001", source_location="Row 2"),
        make_tx("TXN002", source_location="Row 3"),
        make_tx("TXN003", source_location="Row 4"),
    ]
    matches, summary = duplicate_detector.detect(txs, current_file_id=1)
    assert matches == []
    assert summary.total_transactions_examined == 3
    assert summary.unique_transactions == 3
    assert summary.duplicate_transactions == 0
    assert summary.within_file_duplicates == 0
    assert summary.cross_file_duplicates == 0


def test_within_file_duplicate_preserves_first_occurrence():
    txs = [
        make_tx("TXN001", source_location="Row 2"),
        make_tx("TXN002", source_location="Row 3"),
        make_tx("TXN001", source_location="Row 4"),
    ]
    matches, summary = duplicate_detector.detect(txs, current_file_id=10)
    assert len(matches) == 1
    m = matches[0]
    assert m.duplicate_type == "WITHIN_FILE"
    assert m.original_index == 0
    assert m.current_index == 2
    assert m.original_source_location == "Row 2"
    assert m.source_location == "Row 4"
    assert summary.total_transactions_examined == 3
    assert summary.unique_transactions == 2
    assert summary.duplicate_transactions == 1
    assert summary.within_file_duplicates == 1


def test_multiple_duplicates_within_same_file():
    txs = [
        make_tx("TXN001", source_location="Row 2"),
        make_tx("TXN001", source_location="Row 3"),
        make_tx("TXN001", source_location="Row 4"),
        make_tx("TXN002", source_location="Row 5"),
        make_tx("TXN002", source_location="Row 6"),
    ]
    matches, summary = duplicate_detector.detect(txs, current_file_id=1)
    assert len(matches) == 3
    assert summary.total_transactions_examined == 5
    assert summary.unique_transactions == 2
    assert summary.duplicate_transactions == 3
    assert all(m.duplicate_type == "WITHIN_FILE" for m in matches)
    assert matches[0].original_index == 0
    assert matches[1].original_index == 0
    assert matches[2].original_index == 3


def test_case_and_whitespace_normalization_matches_safely():
    txs = [
        make_tx("  txn001 ", sender_id=" buyer_a ", receiver_id=" supplier_1", source_location="Row 2"),
        make_tx("TXN001", sender_id="BUYER_A", receiver_id="SUPPLIER_1 ", source_location="Row 3"),
    ]
    matches, summary = duplicate_detector.detect(txs, current_file_id=1)
    assert len(matches) == 1
    assert matches[0].duplicate_type == "WITHIN_FILE"
    assert summary.unique_transactions == 1
    assert summary.duplicate_transactions == 1


def test_different_trading_partners_with_same_tx_id_are_not_duplicates():
    txs = [
        make_tx("TXN001", sender_id="PARTNER_A", receiver_id="RECEIVER_X", source_location="Row 2"),
        make_tx("TXN001", sender_id="PARTNER_B", receiver_id="RECEIVER_Y", source_location="Row 3"),
        make_tx("TXN001", sender_id="PARTNER_A", receiver_id="RECEIVER_Z", source_location="Row 4"),
    ]
    matches, summary = duplicate_detector.detect(txs, current_file_id=1)
    assert matches == []
    assert summary.unique_transactions == 3
    assert summary.duplicate_transactions == 0


def test_missing_and_empty_transaction_ids_safely_skipped():
    txs = [
        make_tx(None, source_location="Row 2"),
        make_tx("", source_location="Row 3"),
        make_tx("   \t ", source_location="Row 4"),
        make_tx("PO_UNKNOWN_1", source_location="PO1 line 1"),
        make_tx("TXN999", source_location="Row 5"),
    ]
    matches, summary = DuplicateDetector().detect(txs, current_file_id=1)
    assert matches == []
    assert summary.total_transactions_examined == 5
    assert summary.skipped_missing_id == 4
    assert summary.unique_transactions == 1
    assert summary.duplicate_transactions == 0
    assert build_transaction_identity("", "S1", "R1") is None


def test_edi_850_multiple_po1_lines_in_one_st_are_siblings_not_duplicates():
    edi_bytes = (
        b"ISA*00*          *00*          *ZZ*BUYER1        *ZZ*SELLER1       *261201*1200*U*00501*000000011*0*T*:~"
        b"GS*PO*BUYER1*SELLER1*20261201*1200*11*X*005010~"
        b"ST*850*0001~"
        b"BEG*00*SA*PO-SHARED-1**20261201~"
        b"PO1*1*50*EA*10.00**BP*SKU-1~"
        b"PO1*2*25*EA*20.00**BP*SKU-2~"
        b"PO1*3*10*EA*30.00**BP*SKU-3~"
        b"SE*6*0001~"
        b"GE*1*11~"
        b"IEA*1*000000011~"
    )
    parsed = EDIParser().parse("single_st_multi_po1.edi", content_bytes=edi_bytes)
    assert parsed.status == "SUCCESS"
    assert len(parsed.transactions) == 3

    matches, summary = duplicate_detector.detect(parsed.transactions, current_file_id=1)
    assert matches == []
    assert summary.total_transactions_examined == 3
    assert summary.unique_transactions == 3
    assert summary.duplicate_transactions == 0


def test_edi_850_separate_st_transactions_with_same_beg03_are_flagged_as_duplicates():
    edi_bytes = (
        b"ISA*00*          *00*          *ZZ*BUYER1        *ZZ*SELLER1       *261201*1200*U*00501*000000012*0*T*:~"
        b"GS*PO*BUYER1*SELLER1*20261201*1200*12*X*005010~"
        b"ST*850*0001~"
        b"BEG*00*SA*PO-DUP-850**20261201~"
        b"PO1*1*50*EA*10.00**BP*SKU-1~"
        b"PO1*2*25*EA*20.00**BP*SKU-2~"
        b"SE*5*0001~"
        b"ST*850*0002~"
        b"BEG*00*SA*PO-DUP-850**20261201~"
        b"PO1*1*50*EA*10.00**BP*SKU-1~"
        b"SE*4*0002~"
        b"GE*2*12~"
        b"IEA*1*000000012~"
    )
    parsed = EDIParser().parse("multi_st_dup_beg03.edi", content_bytes=edi_bytes)
    assert parsed.status == "SUCCESS"
    assert len(parsed.transactions) == 3
    assert parsed.transactions[0].raw_data["transaction_set_control_number"] == "0001"
    assert parsed.transactions[2].raw_data["transaction_set_control_number"] == "0002"
    assert parsed.transactions[0].raw_data["transaction_set_index"] == 0
    assert parsed.transactions[2].raw_data["transaction_set_index"] == 1

    matches, summary = duplicate_detector.detect(parsed.transactions, current_file_id=1)
    assert len(matches) == 1
    assert matches[0].duplicate_type == "WITHIN_FILE"
    assert matches[0].original_transaction_id == "PO-DUP-850"
    assert matches[0].duplicate_transaction_id == "PO-DUP-850"
    assert matches[0].current_index == 2
    assert summary.total_transactions_examined == 3
    assert summary.unique_transactions == 2
    assert summary.duplicate_transactions == 1
    assert summary.within_file_duplicates == 1
