"""
tests/test_parsers_edi_segments.py
──────────────────────────────────
Tests for individual EDI segment tokenization and position preservation (Phase 6, Section 15.B).
"""
import pytest
from app.parsers.edi_parser import EDIDelimiters, EDIParser


@pytest.fixture
def parser():
    return EDIParser()


@pytest.fixture
def delimiters():
    return EDIDelimiters(element_sep="*", component_sep=":", segment_term="~")


SAMPLE_X12_CONTENT = (
    "ISA*00*          *00*          *ZZ*SENDER01      *ZZ*RECEIVER01    *261130*1200*U*00501*000000001*0*T*:~"
    "GS*PO*SENDER01*RECEIVER01*20261130*1200*1*X*005010~"
    "ST*850*0001~"
    "BEG*00*SA*PO10001**20261130~"
    "REF*DP*001~"
    "N1*BY*BUYER COMPANY*92*BUY01~"
    "N1*SE*SELLER COMPANY*92*SELL01~"
    "PO1*1*100*EA*10.00**BP*PROD101~"
    "SE*8*0001~"
    "GE*1*1~"
    "IEA*1*000000001~"
)


# ── Test 1..10: Parse individual segments ─────────────────────────────────────
def test_tokenize_all_segments(parser, delimiters):
    segments = parser.tokenize_segments(SAMPLE_X12_CONTENT, delimiters)
    assert len(segments) == 11
    seg_names = [s.segment_id for s in segments]
    expected_names = ["ISA", "GS", "ST", "BEG", "REF", "N1", "N1", "PO1", "SE", "GE", "IEA"]
    assert seg_names == expected_names


def test_parse_isa_segment(parser, delimiters):
    segments = parser.tokenize_segments(SAMPLE_X12_CONTENT, delimiters)
    isa = segments[0]
    assert isa.segment_id == "ISA"
    assert isa.get_element(6) == "SENDER01"
    assert isa.get_element(8) == "RECEIVER01"
    assert isa.get_element(13) == "000000001"


def test_parse_gs_segment(parser, delimiters):
    segments = parser.tokenize_segments(SAMPLE_X12_CONTENT, delimiters)
    gs = segments[1]
    assert gs.segment_id == "GS"
    assert gs.get_element(1) == "PO"
    assert gs.get_element(2) == "SENDER01"
    assert gs.get_element(6) == "1"


def test_parse_st_segment(parser, delimiters):
    segments = parser.tokenize_segments(SAMPLE_X12_CONTENT, delimiters)
    st = segments[2]
    assert st.segment_id == "ST"
    assert st.get_element(1) == "850"
    assert st.get_element(2) == "0001"


def test_parse_beg_segment(parser, delimiters):
    segments = parser.tokenize_segments(SAMPLE_X12_CONTENT, delimiters)
    beg = segments[3]
    assert beg.segment_id == "BEG"
    assert beg.get_element(2) == "SA"
    assert beg.get_element(3) == "PO10001"
    assert beg.get_element(5) == "20261130"


def test_parse_ref_segment(parser, delimiters):
    segments = parser.tokenize_segments(SAMPLE_X12_CONTENT, delimiters)
    ref = segments[4]
    assert ref.segment_id == "REF"
    assert ref.get_element(1) == "DP"
    assert ref.get_element(2) == "001"


def test_parse_n1_segments(parser, delimiters):
    segments = parser.tokenize_segments(SAMPLE_X12_CONTENT, delimiters)
    n1_buyer = segments[5]
    n1_seller = segments[6]
    assert n1_buyer.get_element(1) == "BY"
    assert n1_buyer.get_element(2) == "BUYER COMPANY"
    assert n1_seller.get_element(1) == "SE"
    assert n1_seller.get_element(2) == "SELLER COMPANY"


def test_parse_po1_segment(parser, delimiters):
    segments = parser.tokenize_segments(SAMPLE_X12_CONTENT, delimiters)
    po1 = segments[7]
    assert po1.segment_id == "PO1"
    assert po1.get_element(1) == "1"
    assert po1.get_element(2) == "100"
    assert po1.get_element(3) == "EA"
    assert po1.get_element(4) == "10.00"
    assert po1.get_element(6) == "BP"
    assert po1.get_element(7) == "PROD101"


def test_parse_se_segment(parser, delimiters):
    segments = parser.tokenize_segments(SAMPLE_X12_CONTENT, delimiters)
    se = segments[8]
    assert se.segment_id == "SE"
    assert se.get_element(1) == "8"
    assert se.get_element(2) == "0001"


def test_parse_ge_and_iea_segments(parser, delimiters):
    segments = parser.tokenize_segments(SAMPLE_X12_CONTENT, delimiters)
    ge = segments[9]
    iea = segments[10]
    assert ge.segment_id == "GE"
    assert ge.get_element(1) == "1"
    assert ge.get_element(2) == "1"
    assert iea.segment_id == "IEA"
    assert iea.get_element(1) == "1"
    assert iea.get_element(2) == "000000001"


# ── Test 11..12: Preserve segment ordering & positions ────────────────────────
def test_preserve_segment_positions_and_ordering(parser, delimiters):
    segments = parser.tokenize_segments(SAMPLE_X12_CONTENT, delimiters)
    for idx, seg in enumerate(segments):
        assert seg.segment_index == idx + 1
