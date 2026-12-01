"""
tests/test_parsers_csv.py
─────────────────────────
Dedicated unit tests for CSV transaction parsing (Phase 5, Section 12.B).
"""
import pytest
from app.parsers.csv_parser import CSVParser


@pytest.fixture
def csv_parser():
    return CSVParser()


# ── Test 1: Parse a valid CSV file ───────────────────────────────────────────
def test_csv_parse_valid_document(csv_parser):
    csv_data = b"""TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity,Status
TXN1001,COMPANY_A,COMPANY_B,2026-11-29,PROD101,100,ACTIVE
"""
    result = csv_parser.parse(file_path="test.csv", content_bytes=csv_data)
    assert result.status == "SUCCESS"
    assert len(result.transactions) == 1
    assert result.transactions[0].transaction_id == "TXN1001"
    assert result.transactions[0].sender_id == "COMPANY_A"
    assert result.transactions[0].receiver_id == "COMPANY_B"
    assert result.transactions[0].transaction_date == "2026-11-29"
    assert result.transactions[0].product_id == "PROD101"
    assert result.transactions[0].quantity == 100
    assert result.transactions[0].status == "ACTIVE"


# ── Test 2: Read column headers with variations ───────────────────────────────
def test_csv_read_column_headers_flexible(csv_parser):
    csv_data = b"""transaction_id,sender,receiver,date,sku,qty,state
TXN2001,SUPPLIER_X,BUYER_Y,2026-11-30,ITEM_99,50,APPROVED
"""
    result = csv_parser.parse(file_path="test.csv", content_bytes=csv_data)
    assert result.status == "SUCCESS"
    assert result.transactions[0].transaction_id == "TXN2001"
    assert result.transactions[0].sender_id == "SUPPLIER_X"
    assert result.transactions[0].receiver_id == "BUYER_Y"
    assert result.transactions[0].quantity == 50


# ── Test 3: Parse multiple rows ───────────────────────────────────────────────
def test_csv_parse_multiple_rows(csv_parser):
    csv_data = b"""TransactionID,Quantity
TXN01,10
TXN02,20
TXN03,30
TXN04,40
"""
    result = csv_parser.parse(file_path="test.csv", content_bytes=csv_data)
    assert result.status == "SUCCESS"
    assert len(result.transactions) == 4
    assert [t.transaction_id for t in result.transactions] == ["TXN01", "TXN02", "TXN03", "TXN04"]


# ── Test 4: Extract transaction fields correctly ──────────────────────────────
def test_csv_extract_fields_exact(csv_parser):
    csv_data = b"""TransactionID,SenderID,ProductID,Quantity
TXN_TEST_FIELD,SENDER_ABC,PROD_XYZ,125.75
"""
    result = csv_parser.parse(file_path="test.csv", content_bytes=csv_data)
    tx = result.transactions[0]
    assert tx.transaction_id == "TXN_TEST_FIELD"
    assert tx.sender_id == "SENDER_ABC"
    assert tx.product_id == "PROD_XYZ"
    assert tx.quantity == 125.75


# ── Test 5: Preserve row numbers ──────────────────────────────────────────────
def test_csv_preserve_row_numbers(csv_parser):
    csv_data = b"""TransactionID,Quantity
TXN_FIRST,10
TXN_SECOND,20
"""
    result = csv_parser.parse(file_path="test.csv", content_bytes=csv_data)
    assert result.transactions[0].source_location == "Row 2"
    assert result.transactions[1].source_location == "Row 3"


# ── Test 6: Detect missing required columns ───────────────────────────────────
def test_csv_detect_missing_required_columns(csv_parser):
    csv_data = b"""SenderID,ReceiverID,Quantity
COMPANY_A,COMPANY_B,100
"""
    result = csv_parser.parse(file_path="test.csv", content_bytes=csv_data)
    assert result.status == "FAILED"
    assert len(result.transactions) == 0
    assert result.errors[0].code == "MISSING_REQUIRED_COLUMNS"


# ── Test 7: Handle empty CSV files ────────────────────────────────────────────
def test_csv_handle_empty_file(csv_parser):
    result = csv_parser.parse(file_path="test.csv", content_bytes=b"   \r\n")
    assert result.status == "FAILED"
    assert result.errors[0].code == "EMPTY_FILE"


# ── Test 8: Handle missing optional values ────────────────────────────────────
def test_csv_handle_missing_optional_values(csv_parser):
    csv_data = b"""TransactionID,SenderID,ReceiverID,Quantity
TXN_NO_SENDER,,COMPANY_B,
"""
    result = csv_parser.parse(file_path="test.csv", content_bytes=csv_data)
    assert result.status == "SUCCESS"
    assert result.transactions[0].transaction_id == "TXN_NO_SENDER"
    assert result.transactions[0].sender_id is None
    assert result.transactions[0].receiver_id == "COMPANY_B"
    assert result.transactions[0].quantity is None


# ── Test 9: Handle inconsistent row structures (missing transaction_id on a row)
def test_csv_handle_missing_id_on_row(csv_parser):
    csv_data = b"""TransactionID,Quantity
TXN_1,10
,20
TXN_3,30
"""
    result = csv_parser.parse(file_path="test.csv", content_bytes=csv_data)
    assert result.status == "PARTIAL"
    assert len(result.transactions) == 2
    assert len(result.errors) == 1
    assert result.errors[0].code == "MISSING_TRANSACTION_ID"
    assert result.errors[0].source_location == "Row 3"


# ── Test 10: Handle extra values in row ───────────────────────────────────────
def test_csv_handle_extra_values_in_row(csv_parser):
    csv_data = b"""TransactionID,Quantity
TXN_1,10,EXTRA_VAL_1,EXTRA_VAL_2
"""
    result = csv_parser.parse(file_path="test.csv", content_bytes=csv_data)
    assert result.status == "SUCCESS"
    assert len(result.transactions) == 1
    assert len(result.warnings) >= 1
    assert result.warnings[0].code == "EXTRA_VALUES_IN_ROW"


# ── Test 11: Handle invalid quantity conversion ───────────────────────────────
def test_csv_handle_invalid_quantity(csv_parser):
    csv_data = b"""TransactionID,Quantity
TXN_BAD_QTY,NOT_A_NUMBER
TXN_GOOD_QTY,45
"""
    result = csv_parser.parse(file_path="test.csv", content_bytes=csv_data)
    assert result.status == "PARTIAL"
    assert len(result.transactions) == 1
    assert result.transactions[0].transaction_id == "TXN_GOOD_QTY"
    assert len(result.errors) == 1
    assert result.errors[0].code == "INVALID_QUANTITY"
    assert result.errors[0].source_location == "Row 2"


# ── Test 12: Handle duplicate column headers ──────────────────────────────────
def test_csv_handle_duplicate_headers(csv_parser):
    csv_data = b"""TransactionID,Quantity,Quantity
TXN_DUP_HDR,10,20
"""
    result = csv_parser.parse(file_path="test.csv", content_bytes=csv_data)
    assert result.status == "SUCCESS"
    assert len(result.warnings) >= 1
    assert result.warnings[0].code == "DUPLICATE_HEADER"
