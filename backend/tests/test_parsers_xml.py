"""
tests/test_parsers_xml.py
─────────────────────────
Dedicated unit tests for XML transaction parsing (Phase 5, Section 12.A).
"""
import pytest
from app.parsers.xml_parser import XMLParser


@pytest.fixture
def xml_parser():
    return XMLParser()


# ── Test 1: Parse a valid XML file ───────────────────────────────────────────
def test_xml_parse_valid_single_transaction(xml_parser):
    xml_data = b"""<?xml version="1.0" encoding="UTF-8"?>
    <Transactions>
        <Transaction>
            <TransactionID>TXN1001</TransactionID>
            <SenderID>COMPANY_A</SenderID>
            <ReceiverID>COMPANY_B</ReceiverID>
            <TransactionDate>2026-11-29</TransactionDate>
            <ProductID>PROD101</ProductID>
            <Quantity>100</Quantity>
            <Status>ACTIVE</Status>
        </Transaction>
    </Transactions>
    """
    result = xml_parser.parse(file_path="test.xml", content_bytes=xml_data)
    assert result.status == "SUCCESS"
    assert len(result.transactions) == 1
    assert len(result.errors) == 0


# ── Test 2: Extract transaction ID correctly ──────────────────────────────────
def test_xml_extract_transaction_id(xml_parser):
    xml_data = b"""<Transactions><Transaction><TransactionID>TXN-XYZ-999</TransactionID></Transaction></Transactions>"""
    result = xml_parser.parse(file_path="test.xml", content_bytes=xml_data)
    assert result.status == "SUCCESS"
    assert result.transactions[0].transaction_id == "TXN-XYZ-999"


# ── Test 3: Extract sender and receiver IDs ───────────────────────────────────
def test_xml_extract_sender_receiver(xml_parser):
    xml_data = b"""<Transactions><Transaction>
        <TransactionID>TXN1</TransactionID>
        <SenderID>ALPHA_CORP</SenderID>
        <ReceiverID>BETA_LOGISTICS</ReceiverID>
    </Transaction></Transactions>"""
    result = xml_parser.parse(file_path="test.xml", content_bytes=xml_data)
    assert result.transactions[0].sender_id == "ALPHA_CORP"
    assert result.transactions[0].receiver_id == "BETA_LOGISTICS"


# ── Test 4: Extract transaction date ──────────────────────────────────────────
def test_xml_extract_transaction_date(xml_parser):
    xml_data = b"""<Transactions><Transaction>
        <TransactionID>TXN1</TransactionID>
        <TransactionDate>2026-11-29</TransactionDate>
    </Transaction></Transactions>"""
    result = xml_parser.parse(file_path="test.xml", content_bytes=xml_data)
    assert result.transactions[0].transaction_date == "2026-11-29"


# ── Test 5: Extract product information ───────────────────────────────────────
def test_xml_extract_product_id(xml_parser):
    xml_data = b"""<Transactions><Transaction>
        <TransactionID>TXN1</TransactionID>
        <ProductID>SKU-ITEM-8800</ProductID>
    </Transaction></Transactions>"""
    result = xml_parser.parse(file_path="test.xml", content_bytes=xml_data)
    assert result.transactions[0].product_id == "SKU-ITEM-8800"


# ── Test 6: Extract quantity and status ───────────────────────────────────────
def test_xml_extract_quantity_and_status(xml_parser):
    xml_data = b"""<Transactions><Transaction>
        <TransactionID>TXN1</TransactionID>
        <Quantity>250.5</Quantity>
        <Status>APPROVED</Status>
    </Transaction></Transactions>"""
    result = xml_parser.parse(file_path="test.xml", content_bytes=xml_data)
    assert result.transactions[0].quantity == 250.5
    assert result.transactions[0].status == "APPROVED"


# ── Test 7: Parse multiple XML transactions ───────────────────────────────────
def test_xml_parse_multiple_transactions(xml_parser):
    xml_data = b"""<Orders>
        <Order><TransactionID>TXN-1</TransactionID><Quantity>10</Quantity></Order>
        <Order><TransactionID>TXN-2</TransactionID><Quantity>20</Quantity></Order>
        <Order><TransactionID>TXN-3</TransactionID><Quantity>30</Quantity></Order>
    </Orders>"""
    result = xml_parser.parse(file_path="test.xml", content_bytes=xml_data)
    assert result.status == "SUCCESS"
    assert len(result.transactions) == 3
    assert [t.transaction_id for t in result.transactions] == ["TXN-1", "TXN-2", "TXN-3"]


# ── Test 8: Handle malformed XML ──────────────────────────────────────────────
def test_xml_handle_malformed_syntax(xml_parser):
    xml_data = b"""<Transactions><Transaction><TransactionID>TXN1</Transaction>"""  # Missing closing tags
    result = xml_parser.parse(file_path="test.xml", content_bytes=xml_data)
    assert result.status == "FAILED"
    assert len(result.transactions) == 0
    assert len(result.errors) >= 1
    assert result.errors[0].code == "MALFORMED_XML"


# ── Test 9: Handle empty XML ──────────────────────────────────────────────────
def test_xml_handle_empty_file(xml_parser):
    result = xml_parser.parse(file_path="test.xml", content_bytes=b"   \n\t")
    assert result.status == "FAILED"
    assert result.errors[0].code == "EMPTY_FILE"


# ── Test 10: Handle missing transaction elements ──────────────────────────────
def test_xml_handle_no_transaction_elements(xml_parser):
    xml_data = b"""<EmptyRoot></EmptyRoot>"""
    result = xml_parser.parse(file_path="test.xml", content_bytes=xml_data)
    assert result.status == "FAILED"
    assert result.errors[0].code == "NO_TRANSACTIONS_FOUND"


# ── Test 11: Handle missing fields (missing transaction_id) ───────────────────
def test_xml_handle_missing_transaction_id(xml_parser):
    xml_data = b"""<Transactions>
        <Transaction><SenderID>COMPANY_A</SenderID><Quantity>50</Quantity></Transaction>
        <Transaction><TransactionID>TXN-VALID</TransactionID><Quantity>100</Quantity></Transaction>
    </Transactions>"""
    result = xml_parser.parse(file_path="test.xml", content_bytes=xml_data)
    assert result.status == "PARTIAL"
    assert len(result.transactions) == 1
    assert result.transactions[0].transaction_id == "TXN-VALID"
    assert len(result.errors) == 1
    assert result.errors[0].code == "MISSING_TRANSACTION_ID"


# ── Test 12: Handle XML namespaces ────────────────────────────────────────────
def test_xml_handle_namespaces(xml_parser):
    xml_data = b"""<?xml version="1.0"?>
    <b2b:Transactions xmlns:b2b="http://schemas.b2b.org/transactions">
        <b2b:Transaction>
            <b2b:TransactionID>TXN-NS-01</b2b:TransactionID>
            <b2b:SenderID>NS_SENDER</b2b:SenderID>
            <b2b:Quantity>42</b2b:Quantity>
        </b2b:Transaction>
    </b2b:Transactions>"""
    result = xml_parser.parse(file_path="test.xml", content_bytes=xml_data)
    assert result.status == "SUCCESS"
    assert len(result.transactions) == 1
    assert result.transactions[0].transaction_id == "TXN-NS-01"
    assert result.transactions[0].sender_id == "NS_SENDER"
    assert result.transactions[0].quantity == 42
