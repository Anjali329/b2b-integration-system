"""
tests/test_parsers_edi_controls.py
──────────────────────────────────
Tests for control numbers and trailer count checks (Phase 6, Section 15.D).
"""
import pytest
from app.parsers.edi_parser import EDIParser


@pytest.fixture
def parser():
    return EDIParser()


def build_edi(
    isa13="000000001",
    iea02="000000001",
    gs06="1",
    ge02="1",
    st02="0001",
    se02="0001",
    se01="4",  # Actual ST..SE count is 4 (ST, BEG, PO1, SE)
    ge01="1",  # 1 transaction set
    iea01="1", # 1 functional group
) -> bytes:
    return (
        f"ISA*00*          *00*          *ZZ*SENDER01      *ZZ*RECEIVER01    *261130*1200*U*00501*{isa13}*0*T*:~"
        f"GS*PO*SENDER01*RECEIVER01*20261130*1200*{gs06}*X*005010~"
        f"ST*850*{st02}~"
        f"BEG*00*SA*PO10001**20261130~"
        f"PO1*1*100*EA*10.00**BP*PROD101~"
        f"SE*{se01}*{se02}~"
        f"GE*{ge01}*{ge02}~"
        f"IEA*{iea01}*{iea02}~"
    ).encode("utf-8")


# ── Test 1 & 2: ISA13 vs IEA02 Interchange Control Number ────────────────────
def test_matching_isa13_and_iea02(parser):
    result = parser.parse("edi.edi", content_bytes=build_edi(isa13="999", iea02="999"))
    assert not any(e.code == "CONTROL_NUMBER_MISMATCH" for e in result.errors)


def test_mismatching_isa13_and_iea02(parser):
    result = parser.parse("edi.edi", content_bytes=build_edi(isa13="111", iea02="999"))
    assert any(e.code == "CONTROL_NUMBER_MISMATCH" and "ISA13" in e.message for e in result.errors)


# ── Test 3 & 4: GS06 vs GE02 Functional Group Control Number ─────────────────
def test_matching_gs06_and_ge02(parser):
    result = parser.parse("edi.edi", content_bytes=build_edi(gs06="50", ge02="50"))
    assert not any(e.code == "CONTROL_NUMBER_MISMATCH" and "GS06" in e.message for e in result.errors)


def test_mismatching_gs06_and_ge02(parser):
    result = parser.parse("edi.edi", content_bytes=build_edi(gs06="50", ge02="99"))
    assert any(e.code == "CONTROL_NUMBER_MISMATCH" and "GS06" in e.message for e in result.errors)


# ── Test 5 & 6: ST02 vs SE02 Transaction Set Control Number ──────────────────
def test_matching_st02_and_se02(parser):
    result = parser.parse("edi.edi", content_bytes=build_edi(st02="0042", se02="0042"))
    assert not any(e.code == "CONTROL_NUMBER_MISMATCH" and "ST02" in e.message for e in result.errors)


def test_mismatching_st02_and_se02(parser):
    result = parser.parse("edi.edi", content_bytes=build_edi(st02="0042", se02="9999"))
    assert any(e.code == "CONTROL_NUMBER_MISMATCH" and "ST02" in e.message for e in result.errors)


# ── Test 7 & 8: SE01 Segment Count Check ──────────────────────────────────────
def test_correct_se01_segment_count(parser):
    # ST, BEG, PO1, SE = 4 segments
    result = parser.parse("edi.edi", content_bytes=build_edi(se01="4"))
    assert not any(e.code == "INVALID_SEGMENT_COUNT" for e in result.errors)


def test_incorrect_se01_segment_count(parser):
    # Claiming 10 segments when only 4 exist
    result = parser.parse("edi.edi", content_bytes=build_edi(se01="10"))
    assert any(e.code == "INVALID_SEGMENT_COUNT" for e in result.errors)


# ── Test 9 & 10: GE01 Transaction Set Count Check ─────────────────────────────
def test_correct_ge01_transaction_count(parser):
    result = parser.parse("edi.edi", content_bytes=build_edi(ge01="1"))
    assert not any(e.code == "INVALID_TRANSACTION_COUNT" for e in result.errors)


def test_incorrect_ge01_transaction_count(parser):
    # Claiming 5 transaction sets when only 1 exists
    result = parser.parse("edi.edi", content_bytes=build_edi(ge01="5"))
    assert any(e.code == "INVALID_TRANSACTION_COUNT" for e in result.errors)


# ── Test 11 & 12: IEA01 Functional Group Count Check ──────────────────────────
def test_correct_iea01_group_count(parser):
    result = parser.parse("edi.edi", content_bytes=build_edi(iea01="1"))
    assert not any(e.code == "INVALID_GROUP_COUNT" for e in result.errors)


def test_incorrect_iea01_group_count(parser):
    # Claiming 3 functional groups when only 1 exists
    result = parser.parse("edi.edi", content_bytes=build_edi(iea01="3"))
    assert any(e.code == "INVALID_GROUP_COUNT" for e in result.errors)
