"""
tests/test_parsers_edi_schema.py
────────────────────────────────
Tests verifying that the EDI parser produces output compatible with CommonTransaction (Phase 6, Section 15.F).
"""
import pytest
from app.parsers.edi_parser import EDIParser
from app.schemas.transaction import CommonTransaction


@pytest.fixture
def parser():
    return EDIParser()


EDI_TEST_DATA = (
    b"ISA*00*          *00*          *ZZ*ACME_SUPPLY   *ZZ*MEGA_RETAIL   *261130*1200*U*00501*000000001*0*T*:~"
    b"GS*PO*ACME_SUPPLY*MEGA_RETAIL*20261130*1200*1*X*005010~"
    b"ST*850*0001~"
    b"BEG*00*SA*PO-2026-X1**20261130~"
    b"PO1*1*100*EA*15.00**BP*ITEM-101~"
    b"PO1*2*200*EA*25.00**VN*ITEM-202~"
    b"SE*5*0001~"
    b"GE*1*1~"
    b"IEA*1*000000001~"
)


# ── Test 1: EDI parser returns CommonTransaction objects ─────────────────────
def test_edi_returns_common_transaction_instances(parser):
    result = parser.parse("order.edi", content_bytes=EDI_TEST_DATA)
    assert len(result.transactions) == 2
    for tx in result.transactions:
        assert isinstance(tx, CommonTransaction)


# ── Test 2: Uses exact same field names as Phase 5 ───────────────────────────
def test_edi_field_names_conform_to_phase_5_schema(parser):
    tx = parser.parse("order.edi", content_bytes=EDI_TEST_DATA).transactions[0]
    expected_fields = {
        "transaction_id",
        "sender_id",
        "receiver_id",
        "transaction_date",
        "product_id",
        "quantity",
        "status",
        "source_location",
        "raw_data",
    }
    assert expected_fields.issubset(set(tx.model_dump().keys()))


# ── Test 3: Multiple PO1 lines produce multiple normalized records ────────────
def test_multiple_lines_multiple_records(parser):
    result = parser.parse("order.edi", content_bytes=EDI_TEST_DATA)
    assert len(result.transactions) == 2


# ── Test 4: Each line retains correct product ID and quantity ─────────────────
def test_each_line_correct_product_and_quantity(parser):
    txs = parser.parse("order.edi", content_bytes=EDI_TEST_DATA).transactions
    assert txs[0].product_id == "ITEM-101"
    assert txs[0].quantity == 100
    assert txs[1].product_id == "ITEM-202"
    assert txs[1].quantity == 200


# ── Test 5: Shared transaction information is preserved ───────────────────────
def test_shared_transaction_info_preserved(parser):
    txs = parser.parse("order.edi", content_bytes=EDI_TEST_DATA).transactions
    for tx in txs:
        assert tx.transaction_id == "PO-2026-X1"
        assert tx.sender_id == "ACME_SUPPLY"
        assert tx.receiver_id == "MEGA_RETAIL"
        assert tx.transaction_date == "2026-11-30"
        assert tx.status == "ACTIVE"


# ── Test 6: Raw segment data is preserved appropriately ───────────────────────
def test_raw_segment_data_preserved(parser):
    txs = parser.parse("order.edi", content_bytes=EDI_TEST_DATA).transactions
    assert txs[0].raw_data["po_line_number"] == "1"
    assert txs[1].raw_data["po_line_number"] == "2"
    assert txs[0].raw_data["unit_price"] == "15.00"
    assert txs[1].raw_data["unit_price"] == "25.00"
