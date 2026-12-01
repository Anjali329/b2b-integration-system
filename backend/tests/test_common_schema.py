"""
tests/test_common_schema.py
───────────────────────────
Tests verifying the Common Transaction Schema and cross-format equivalence (Section 12.D).
Proves that equivalent XML, CSV, and JSON inputs produce equivalent normalized transaction records.
"""
from decimal import Decimal
import pytest
from app.parsers.csv_parser import CSVParser
from app.parsers.json_parser import JSONParser
from app.parsers.xml_parser import XMLParser
from app.schemas.transaction import CommonTransaction


# ── Equivalent Business Transaction Samples Across Formats ────────────────────
XML_EQUIVALENT_DATA = b"""<?xml version="1.0" encoding="UTF-8"?>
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

CSV_EQUIVALENT_DATA = b"""TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity,Status
TXN1001,COMPANY_A,COMPANY_B,2026-11-29,PROD101,100,ACTIVE
"""

JSON_EQUIVALENT_DATA = b"""{
    "transactions": [
        {
            "transaction_id": "TXN1001",
            "sender_id": "COMPANY_A",
            "receiver_id": "COMPANY_B",
            "transaction_date": "2026-11-29",
            "product_id": "PROD101",
            "quantity": 100,
            "status": "ACTIVE"
        }
    ]
}
"""


# ── Test 1: All parsers return CommonTransaction instances ───────────────────
def test_all_parsers_return_common_transaction_instances():
    xml_p = XMLParser()
    csv_p = CSVParser()
    json_p = JSONParser()

    xml_res = xml_p.parse("sample.xml", content_bytes=XML_EQUIVALENT_DATA)
    csv_res = csv_p.parse("sample.csv", content_bytes=CSV_EQUIVALENT_DATA)
    json_res = json_p.parse("sample.json", content_bytes=JSON_EQUIVALENT_DATA)

    assert isinstance(xml_res.transactions[0], CommonTransaction)
    assert isinstance(csv_res.transactions[0], CommonTransaction)
    assert isinstance(json_res.transactions[0], CommonTransaction)


# ── Test 2: Equivalent XML, CSV, JSON inputs produce equivalent transactions ──
def test_cross_format_equivalence():
    """
    CRITICAL VERIFICATION:
    The same business transaction represented in XML, CSV, or JSON
    must produce identical normalized transaction data.
    """
    xml_tx = XMLParser().parse("sample.xml", XML_EQUIVALENT_DATA).transactions[0]
    csv_tx = CSVParser().parse("sample.csv", CSV_EQUIVALENT_DATA).transactions[0]
    json_tx = JSONParser().parse("sample.json", JSON_EQUIVALENT_DATA).transactions[0]

    # Verify identical values across all 7 core fields
    for tx in (xml_tx, csv_tx, json_tx):
        assert tx.transaction_id == "TXN1001"
        assert tx.sender_id == "COMPANY_A"
        assert tx.receiver_id == "COMPANY_B"
        assert tx.transaction_date == "2026-11-29"
        assert tx.product_id == "PROD101"
        assert tx.quantity == 100
        assert tx.status == "ACTIVE"

    # Compare pairwise normalized dictionaries (excluding source-specific location & raw_data)
    def clean_dict(t: CommonTransaction):
        return {
            "transaction_id": t.transaction_id,
            "sender_id": t.sender_id,
            "receiver_id": t.receiver_id,
            "transaction_date": t.transaction_date,
            "product_id": t.product_id,
            "quantity": t.quantity,
            "status": t.status,
        }

    assert clean_dict(xml_tx) == clean_dict(csv_tx) == clean_dict(json_tx)


# ── Test 3: Correct data types on normalized fields ───────────────────────────
def test_normalized_field_data_types():
    tx = JSONParser().parse("sample.json", JSON_EQUIVALENT_DATA).transactions[0]
    assert isinstance(tx.transaction_id, str)
    assert isinstance(tx.sender_id, str)
    assert isinstance(tx.receiver_id, str)
    assert isinstance(tx.transaction_date, str)
    assert isinstance(tx.product_id, str)
    assert isinstance(tx.quantity, (int, float, Decimal))
    assert isinstance(tx.status, str)


# ── Test 4: Multiple transaction records extraction across formats ────────────
def test_multiple_records_across_all_formats():
    xml_multi = b"""<Transactions>
        <Transaction><TransactionID>T1</TransactionID><Quantity>10</Quantity></Transaction>
        <Transaction><TransactionID>T2</TransactionID><Quantity>20</Quantity></Transaction>
    </Transactions>"""
    csv_multi = b"TransactionID,Quantity\nT1,10\nT2,20\n"
    json_multi = b'[{"transaction_id": "T1", "quantity": 10}, {"transaction_id": "T2", "quantity": 20}]'

    xml_txs = XMLParser().parse("m.xml", xml_multi).transactions
    csv_txs = CSVParser().parse("m.csv", csv_multi).transactions
    json_txs = JSONParser().parse("m.json", json_multi).transactions

    assert len(xml_txs) == len(csv_txs) == len(json_txs) == 2
    assert [t.transaction_id for t in xml_txs] == [t.transaction_id for t in csv_txs] == [t.transaction_id for t in json_txs] == ["T1", "T2"]
    assert [t.quantity for t in xml_txs] == [t.quantity for t in csv_txs] == [t.quantity for t in json_txs] == [10, 20]


# ── Test 5: Source metadata (location marker) is preserved ────────────────────
def test_source_metadata_preserved():
    xml_tx = XMLParser().parse("sample.xml", XML_EQUIVALENT_DATA).transactions[0]
    csv_tx = CSVParser().parse("sample.csv", CSV_EQUIVALENT_DATA).transactions[0]
    json_tx = JSONParser().parse("sample.json", JSON_EQUIVALENT_DATA).transactions[0]

    assert xml_tx.source_location == "Transaction[0]"
    assert csv_tx.source_location == "Row 2"
    assert json_tx.source_location == "Transaction[0]"


# ── Test 6: Missing values are not silently fabricated ────────────────────────
def test_missing_values_not_fabricated():
    csv_partial = b"TransactionID\nTXN_PARTIAL\n"
    tx = CSVParser().parse("p.csv", csv_partial).transactions[0]
    assert tx.transaction_id == "TXN_PARTIAL"
    assert tx.sender_id is None
    assert tx.receiver_id is None
    assert tx.transaction_date is None
    assert tx.product_id is None
    assert tx.quantity is None
