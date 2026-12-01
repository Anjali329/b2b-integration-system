"""
tests/test_parsers_edi_structure.py
───────────────────────────────────
Tests for required ANSI X12 segments, ordering, and transaction types (Phase 6, Section 15.C).
"""
import pytest
from app.parsers.edi_parser import EDIParser


@pytest.fixture
def parser():
    return EDIParser()


VALID_850_BYTES = (
    b"ISA*00*          *00*          *ZZ*SENDER01      *ZZ*RECEIVER01    *261130*1200*U*00501*000000001*0*T*:~"
    b"GS*PO*SENDER01*RECEIVER01*20261130*1200*1*X*005010~"
    b"ST*850*0001~"
    b"BEG*00*SA*PO10001**20261130~"
    b"PO1*1*100*EA*10.00**BP*PROD101~"
    b"SE*4*0001~"
    b"GE*1*1~"
    b"IEA*1*000000001~"
)


# ── Test 1: Valid complete 850 transaction ────────────────────────────────────
def test_valid_complete_850(parser):
    result = parser.parse("valid_850.edi", content_bytes=VALID_850_BYTES)
    assert result.status == "SUCCESS"
    assert len(result.transactions) == 1
    assert result.transactions[0].transaction_id == "PO10001"
    assert len(result.errors) == 0


# ── Test 2: Missing ISA ───────────────────────────────────────────────────────
def test_missing_isa(parser):
    content = b"GS*PO*SENDER*RECEIVER*20261130*1200*1*X*005010~ST*850*0001~"
    result = parser.parse("no_isa.edi", content_bytes=content)
    assert result.status == "FAILED"
    assert any(e.code == "MISSING_ISA" for e in result.errors)


# ── Test 3: Missing GS ───────────────────────────────────────────────────────
def test_missing_gs(parser):
    content = (
        b"ISA*00*          *00*          *ZZ*SENDER01      *ZZ*RECEIVER01    *261130*1200*U*00501*000000001*0*T*:~"
        b"ST*850*0001~BEG*00*SA*PO1**20261130~PO1*1*10*EA*1.0**BP*P1~SE*4*0001~IEA*1*000000001~"
    )
    result = parser.parse("no_gs.edi", content_bytes=content)
    assert result.status == "FAILED"
    assert any(e.code == "MISSING_GS" for e in result.errors)


# ── Test 4: Missing ST ───────────────────────────────────────────────────────
def test_missing_st(parser):
    content = (
        b"ISA*00*          *00*          *ZZ*SENDER01      *ZZ*RECEIVER01    *261130*1200*U*00501*000000001*0*T*:~"
        b"GS*PO*S1*R1*20261130*1200*1*X*005010~BEG*00*SA*PO1**20261130~PO1*1*10*EA*1.0**BP*P1~SE*4*0001~GE*1*1~IEA*1*000000001~"
    )
    result = parser.parse("no_st.edi", content_bytes=content)
    assert result.status == "FAILED"
    assert any(e.code == "MISSING_ST" for e in result.errors)


# ── Test 5: Missing BEG ───────────────────────────────────────────────────────
def test_missing_beg(parser):
    content = (
        b"ISA*00*          *00*          *ZZ*SENDER01      *ZZ*RECEIVER01    *261130*1200*U*00501*000000001*0*T*:~"
        b"GS*PO*S1*R1*20261130*1200*1*X*005010~ST*850*0001~PO1*1*10*EA*1.0**BP*P1~SE*3*0001~GE*1*1~IEA*1*000000001~"
    )
    result = parser.parse("no_beg.edi", content_bytes=content)
    assert result.status == "FAILED"
    assert any(e.code == "MISSING_BEG" for e in result.errors)


# ── Test 6: Missing PO1 ───────────────────────────────────────────────────────
def test_missing_po1(parser):
    content = (
        b"ISA*00*          *00*          *ZZ*SENDER01      *ZZ*RECEIVER01    *261130*1200*U*00501*000000001*0*T*:~"
        b"GS*PO*S1*R1*20261130*1200*1*X*005010~ST*850*0001~BEG*00*SA*PO1**20261130~SE*3*0001~GE*1*1~IEA*1*000000001~"
    )
    result = parser.parse("no_po1.edi", content_bytes=content)
    assert result.status == "FAILED"
    assert any(e.code == "MISSING_PO1" for e in result.errors)


# ── Test 7: Missing SE ───────────────────────────────────────────────────────
def test_missing_se(parser):
    content = (
        b"ISA*00*          *00*          *ZZ*SENDER01      *ZZ*RECEIVER01    *261130*1200*U*00501*000000001*0*T*:~"
        b"GS*PO*S1*R1*20261130*1200*1*X*005010~ST*850*0001~BEG*00*SA*PO1**20261130~PO1*1*10*EA*1.0**BP*P1~GE*1*1~IEA*1*000000001~"
    )
    result = parser.parse("no_se.edi", content_bytes=content)
    assert result.status == "FAILED"
    assert any(e.code == "MISSING_SE" for e in result.errors)


# ── Test 8: Missing GE ───────────────────────────────────────────────────────
def test_missing_ge(parser):
    content = (
        b"ISA*00*          *00*          *ZZ*SENDER01      *ZZ*RECEIVER01    *261130*1200*U*00501*000000001*0*T*:~"
        b"GS*PO*S1*R1*20261130*1200*1*X*005010~ST*850*0001~BEG*00*SA*PO1**20261130~PO1*1*10*EA*1.0**BP*P1~SE*4*0001~IEA*1*000000001~"
    )
    result = parser.parse("no_ge.edi", content_bytes=content)
    assert result.status == "FAILED"
    assert any(e.code == "MISSING_GE" for e in result.errors)


# ── Test 9: Missing IEA ──────────────────────────────────────────────────────
def test_missing_iea(parser):
    content = (
        b"ISA*00*          *00*          *ZZ*SENDER01      *ZZ*RECEIVER01    *261130*1200*U*00501*000000001*0*T*:~"
        b"GS*PO*S1*R1*20261130*1200*1*X*005010~ST*850*0001~BEG*00*SA*PO1**20261130~PO1*1*10*EA*1.0**BP*P1~SE*4*0001~GE*1*1~"
    )
    result = parser.parse("no_iea.edi", content_bytes=content)
    assert result.status == "FAILED"
    assert any(e.code == "MISSING_IEA" for e in result.errors)


# ── Test 10: Incorrect segment ordering ───────────────────────────────────────
def test_incorrect_segment_ordering(parser):
    # Place BEG before ST
    content = (
        b"ISA*00*          *00*          *ZZ*SENDER01      *ZZ*RECEIVER01    *261130*1200*U*00501*000000001*0*T*:~"
        b"GS*PO*S1*R1*20261130*1200*1*X*005010~BEG*00*SA*PO1**20261130~ST*850*0001~PO1*1*10*EA*1.0**BP*P1~SE*4*0001~GE*1*1~IEA*1*000000001~"
    )
    result = parser.parse("bad_order.edi", content_bytes=content)
    assert result.status == "FAILED"
    assert any(e.code == "MALFORMED_EDI" for e in result.errors)


# ── Test 11: Unsupported transaction type (e.g. 810 Invoice) ──────────────────
def test_unsupported_transaction_type(parser):
    content = (
        b"ISA*00*          *00*          *ZZ*SENDER01      *ZZ*RECEIVER01    *261130*1200*U*00501*000000001*0*T*:~"
        b"GS*IN*S1*R1*20261130*1200*1*X*005010~"
        b"ST*810*0001~"  # Invoice instead of 850 Purchase Order
        b"BIG*20261130*INV1001~"
        b"SE*3*0001~"
        b"GE*1*1~"
        b"IEA*1*000000001~"
    )
    result = parser.parse("invoice_810.edi", content_bytes=content)
    assert result.status == "FAILED"
    assert any(e.code == "UNSUPPORTED_TRANSACTION_TYPE" for e in result.errors)
