"""
tests/test_parsers_json.py
──────────────────────────
Dedicated unit tests for JSON transaction parsing (Phase 5, Section 12.C).
"""
import pytest
from app.parsers.json_parser import JSONParser


@pytest.fixture
def json_parser():
    return JSONParser()


# ── Test 1: Parse a single transaction object ─────────────────────────────────
def test_json_parse_single_transaction(json_parser):
    json_data = b"""{
        "transaction_id": "TXN1001",
        "sender_id": "COMPANY_A",
        "receiver_id": "COMPANY_B",
        "transaction_date": "2026-11-29",
        "product_id": "PROD101",
        "quantity": 100,
        "status": "ACTIVE"
    }"""
    result = json_parser.parse(file_path="test.json", content_bytes=json_data)
    assert result.status == "SUCCESS"
    assert len(result.transactions) == 1
    assert result.transactions[0].transaction_id == "TXN1001"
    assert result.transactions[0].sender_id == "COMPANY_A"
    assert result.transactions[0].quantity == 100


# ── Test 2: Parse an array of transactions ────────────────────────────────────
def test_json_parse_array_of_transactions(json_parser):
    json_data = b"""[
        {"transaction_id": "TXN_A", "quantity": 15},
        {"transaction_id": "TXN_B", "quantity": 30}
    ]"""
    result = json_parser.parse(file_path="test.json", content_bytes=json_data)
    assert result.status == "SUCCESS"
    assert len(result.transactions) == 2
    assert [t.transaction_id for t in result.transactions] == ["TXN_A", "TXN_B"]


# ── Test 3: Parse an object containing a transactions array ───────────────────
def test_json_parse_enveloped_transactions(json_parser):
    json_data = b"""{
        "transactions": [
            {"transaction_id": "TXN1001", "sender_id": "CO_A", "quantity": 100},
            {"transaction_id": "TXN1002", "sender_id": "CO_B", "quantity": 50}
        ]
    }"""
    result = json_parser.parse(file_path="test.json", content_bytes=json_data)
    assert result.status == "SUCCESS"
    assert len(result.transactions) == 2
    assert result.transactions[0].transaction_id == "TXN1001"
    assert result.transactions[1].transaction_id == "TXN1002"


# ── Test 4: Extract transaction fields correctly ──────────────────────────────
def test_json_extract_fields_exact(json_parser):
    json_data = b"""{
        "transaction_id": "TXN_EXACT",
        "sender_id": "SENDER_ONE",
        "receiver_id": "RECV_TWO",
        "transaction_date": "2026-11-29",
        "product_id": "PART_999",
        "quantity": 77.25,
        "status": "PENDING"
    }"""
    result = json_parser.parse(file_path="test.json", content_bytes=json_data)
    tx = result.transactions[0]
    assert tx.transaction_id == "TXN_EXACT"
    assert tx.sender_id == "SENDER_ONE"
    assert tx.receiver_id == "RECV_TWO"
    assert tx.transaction_date == "2026-11-29"
    assert tx.product_id == "PART_999"
    assert tx.quantity == 77.25
    assert tx.status == "PENDING"


# ── Test 5: Handle malformed JSON ─────────────────────────────────────────────
def test_json_handle_malformed_syntax(json_parser):
    json_data = b"""{"transaction_id": "TXN1", "quantity": }"""  # Missing value
    result = json_parser.parse(file_path="test.json", content_bytes=json_data)
    assert result.status == "FAILED"
    assert len(result.errors) >= 1
    assert result.errors[0].code == "MALFORMED_JSON"


# ── Test 6: Handle empty JSON ─────────────────────────────────────────────────
def test_json_handle_empty_file(json_parser):
    result = json_parser.parse(file_path="test.json", content_bytes=b"   ")
    assert result.status == "FAILED"
    assert result.errors[0].code == "EMPTY_FILE"


# ── Test 7: Handle unsupported root structures (e.g. primitive values) ────────
def test_json_handle_unsupported_root_primitive(json_parser):
    result = json_parser.parse(file_path="test.json", content_bytes=b"12345")
    assert result.status == "FAILED"
    assert result.errors[0].code == "UNSUPPORTED_STRUCTURE"


# ── Test 8: Handle missing transaction collections ────────────────────────────
def test_json_handle_no_transactions_collection(json_parser):
    json_data = b"""{"unrelated_key": "some_value", "meta": 123}"""
    result = json_parser.parse(file_path="test.json", content_bytes=json_data)
    assert result.status == "FAILED"
    assert result.errors[0].code == "NO_TRANSACTIONS_FOUND"


# ── Test 9: Handle missing transaction_id field ───────────────────────────────
def test_json_handle_missing_transaction_id(json_parser):
    json_data = b"""[
        {"sender_id": "CO_A", "quantity": 10},
        {"transaction_id": "TXN_GOOD", "quantity": 20}
    ]"""
    result = json_parser.parse(file_path="test.json", content_bytes=json_data)
    assert result.status == "PARTIAL"
    assert len(result.transactions) == 1
    assert result.transactions[0].transaction_id == "TXN_GOOD"
    assert len(result.errors) == 1
    assert result.errors[0].code == "MISSING_TRANSACTION_ID"


# ── Test 10: Handle incorrect data types / invalid quantity ───────────────────
def test_json_handle_invalid_quantity(json_parser):
    json_data = b"""[
        {"transaction_id": "TXN_BAD_QTY", "quantity": "invalid_number"}
    ]"""
    result = json_parser.parse(file_path="test.json", content_bytes=json_data)
    assert result.status == "FAILED"
    assert len(result.transactions) == 0
    assert result.errors[0].code == "INVALID_QUANTITY"
