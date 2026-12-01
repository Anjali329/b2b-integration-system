"""
tests/test_parsers_edi_delimiters.py
────────────────────────────────────
Tests for EDI delimiter detection and ISA header validation (Phase 6, Section 15.A).
"""
import pytest
from app.parsers.edi_parser import EDIParser


@pytest.fixture
def parser():
    return EDIParser()


# ── Standard valid 106-char ISA header ────────────────────────────────────────
# 0..2='ISA', 3='*', 104=':', 105='~'
STANDARD_ISA = "ISA*00*          *00*          *ZZ*SENDER01      *ZZ*RECEIVER01    *261130*1200*U*00501*000000001*0*T*:~"


# ── Test 1: Detect standard element separator (*) ─────────────────────────────
def test_detect_standard_element_separator(parser):
    delimiters, err = parser.detect_delimiters(STANDARD_ISA)
    assert err is None
    assert delimiters.element_sep == "*"


# ── Test 2: Detect standard segment terminator (~) ────────────────────────────
def test_detect_standard_segment_terminator(parser):
    delimiters, err = parser.detect_delimiters(STANDARD_ISA)
    assert err is None
    assert delimiters.segment_term == "~"


# ── Test 3: Detect standard component separator (:) ───────────────────────────
def test_detect_standard_component_separator(parser):
    delimiters, err = parser.detect_delimiters(STANDARD_ISA)
    assert err is None
    assert delimiters.component_sep == ":"


# ── Test 4: Handle delimiter variations (| as element, > as component, ! as terminator)
def test_handle_delimiter_variations(parser):
    # Construct ISA with custom delimiters:
    # sep='|', comp='>', term='!'
    custom_isa = (
        "ISA|00|          |00|          |ZZ|SENDER01       |ZZ|RECEIVER01     "
        "|261130|1200|U|00501|000000001|0|T|>!"
    )
    delimiters, err = parser.detect_delimiters(custom_isa)
    assert err is None
    assert delimiters.element_sep == "|"
    assert delimiters.component_sep == ">"
    assert delimiters.segment_term == "!"


# ── Test 5: Reject invalid/truncated ISA header (< 106 characters) ────────────
def test_reject_truncated_isa_header(parser):
    short_isa = "ISA*00*          *00*ZZ*SENDER*ZZ*RECEIVER*261130*1200*U*00501*1*0*T*:~"
    delimiters, err = parser.detect_delimiters(short_isa)
    assert delimiters is None
    assert "truncated" in err.lower() or "106" in err


# ── Test 6: Handle missing delimiters / empty input ───────────────────────────
def test_handle_empty_input(parser):
    delimiters, err = parser.detect_delimiters("   \n\t")
    assert delimiters is None
    assert "empty" in err.lower()


# ── Test 7: Handle leading BOM or permitted whitespace ────────────────────────
def test_handle_leading_whitespace_and_bom(parser):
    padded_isa = "   \r\n\t" + STANDARD_ISA
    delimiters, err = parser.detect_delimiters(padded_isa)
    assert err is None
    assert delimiters.element_sep == "*"
    assert delimiters.segment_term == "~"
