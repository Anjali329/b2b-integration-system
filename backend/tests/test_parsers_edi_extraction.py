"""
tests/test_parsers_edi_extraction.py
────────────────────────────────────
Tests for data extraction from X12 850 segments (Phase 6, Section 15.E).
"""
import pytest
from app.parsers.edi_parser import EDIParser


@pytest.fixture
def parser():
    return EDIParser()


MULTILINE_850_BYTES = (
    b"ISA*00*          *00*          *ZZ*SENDER_CORP   *ZZ*RECEIVER_CORP *261130*1200*U*00501*000000001*0*T*:~"
    b"GS*PO*SENDER_CORP*RECEIVER_CORP*20261130*1200*1*X*005010~"
    b"ST*850*0001~"
    b"BEG*00*SA*PO-GLOBAL-999**20261130~"
    b"REF*DP*DEPT-A1~"
    b"N1*BY*GLOBAL BUYER CORP*92*BUYER99~"
    b"N1*SE*PRIMARY SELLER INC*92*SELLER88~"
    b"PO1*1*150*EA*25.50**BP*PROD-AAA~"
    b"PO1*2*300*CA*12.00**VN*PROD-BBB~"
    b"SE*8*0001~"
    b"GE*1*1~"
    b"IEA*1*000000001~"
)


# ── Test 1: Extract purchase order number (BEG03) ─────────────────────────────
def test_extract_purchase_order_number(parser):
    result = parser.parse("po.edi", content_bytes=MULTILINE_850_BYTES)
    assert result.status == "SUCCESS"
    assert result.transactions[0].transaction_id == "PO-GLOBAL-999"


# ── Test 2: Extract sender ID (ISA06) ─────────────────────────────────────────
def test_extract_sender_id(parser):
    result = parser.parse("po.edi", content_bytes=MULTILINE_850_BYTES)
    assert result.transactions[0].sender_id == "SENDER_CORP"


# ── Test 3: Extract receiver ID (ISA08) ───────────────────────────────────────
def test_extract_receiver_id(parser):
    result = parser.parse("po.edi", content_bytes=MULTILINE_850_BYTES)
    assert result.transactions[0].receiver_id == "RECEIVER_CORP"


# ── Test 4: Extract purchase order date (BEG05 normalized) ────────────────────
def test_extract_purchase_order_date(parser):
    result = parser.parse("po.edi", content_bytes=MULTILINE_850_BYTES)
    assert result.transactions[0].transaction_date == "2026-11-30"


# ── Test 5: Extract product identifier from qualifier pair ───────────────────
def test_extract_product_identifier(parser):
    result = parser.parse("po.edi", content_bytes=MULTILINE_850_BYTES)
    assert result.transactions[0].product_id == "PROD-AAA"
    assert result.transactions[1].product_id == "PROD-BBB"


# ── Test 6: Extract quantity ──────────────────────────────────────────────────
def test_extract_quantity_numeric(parser):
    result = parser.parse("po.edi", content_bytes=MULTILINE_850_BYTES)
    assert result.transactions[0].quantity == 150
    assert result.transactions[1].quantity == 300


# ── Test 7: Extract multiple PO1 lines ────────────────────────────────────────
def test_extract_multiple_po1_lines(parser):
    result = parser.parse("po.edi", content_bytes=MULTILINE_850_BYTES)
    assert len(result.transactions) == 2
    # Both lines belong to the same PO number
    assert result.transactions[0].transaction_id == result.transactions[1].transaction_id == "PO-GLOBAL-999"
    # But have their own products and quantities
    assert result.transactions[0].product_id != result.transactions[1].product_id


# ── Test 8: Extract N1 buyer and seller information ───────────────────────────
def test_extract_n1_parties(parser):
    result = parser.parse("po.edi", content_bytes=MULTILINE_850_BYTES)
    raw_data = result.transactions[0].raw_data
    assert "parties" in raw_data
    assert raw_data["parties"]["BY"]["name"] == "GLOBAL BUYER CORP"
    assert raw_data["parties"]["SE"]["name"] == "PRIMARY SELLER INC"


# ── Test 9: Extract REF reference information ─────────────────────────────────
def test_extract_ref_identifiers(parser):
    result = parser.parse("po.edi", content_bytes=MULTILINE_850_BYTES)
    raw_data = result.transactions[0].raw_data
    assert "reference_information" in raw_data
    assert raw_data["reference_information"]["DP"] == "DEPT-A1"


# ── Test 10: Preserve unit of measure ─────────────────────────────────────────
def test_preserve_unit_of_measure(parser):
    result = parser.parse("po.edi", content_bytes=MULTILINE_850_BYTES)
    assert result.transactions[0].raw_data["unit_of_measure"] == "EA"
    assert result.transactions[1].raw_data["unit_of_measure"] == "CA"


# ── Test 11: Preserve unit price ──────────────────────────────────────────────
def test_preserve_unit_price(parser):
    result = parser.parse("po.edi", content_bytes=MULTILINE_850_BYTES)
    assert result.transactions[0].raw_data["unit_price"] == "25.50"
    assert result.transactions[1].raw_data["unit_price"] == "12.00"


# ── Test 12: Preserve source locations ────────────────────────────────────────
def test_preserve_source_locations(parser):
    result = parser.parse("po.edi", content_bytes=MULTILINE_850_BYTES)
    assert result.transactions[0].source_location == "PO1 line 1"
    assert result.transactions[1].source_location == "PO1 line 2"
