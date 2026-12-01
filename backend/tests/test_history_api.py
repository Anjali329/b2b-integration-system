"""
tests/test_history_api.py
─────────────────────────
Tests for Phase 10 History APIs:
  • File Processing History (tests 1..5, honest parsing_status=NOT_TRACKED, run history count)
  • Transaction History (tests 6..11, partner-scoped identity, same-file error correlation)
  • Duplicate History (tests 18..22, WITHIN_FILE, CROSS_FILE from either file, join count accuracy)
  • Filtering, Sorting, Pagination & Timezone-aware Date Ranges around midnight (tests 23..29)
  • Read-only Data Integrity (tests 30..31)
"""
from datetime import datetime, timezone
import io
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.database.session import Base, get_db
from app.main import app
from app.models.duplicate_record import DuplicateRecord
from app.models.transaction import Transaction
from app.models.uploaded_file import UploadedFile
from app.models.validation_run import ValidationRun
from app.reports.aggregations import parse_utc_date_range


@pytest.fixture
def client_and_db(tmp_path, monkeypatch):
    test_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(test_engine, "connect")
    def set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=test_engine)
    TestingSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    session = TestingSession()

    def override_get_db():
        try:
            yield session
        finally:
            pass

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    app.dependency_overrides[get_db] = override_get_db

    with TestClient(app) as client:
        yield client, session

    app.dependency_overrides.clear()
    session.close()
    Base.metadata.drop_all(bind=test_engine)
    test_engine.dispose()


def _upload(client: TestClient, fname: str, content: bytes, ctype: str = "text/csv") -> int:
    up = client.post("/api/files/upload", files={"file": (fname, io.BytesIO(content), ctype)})
    assert up.status_code == 201
    return up.json()["file"]["id"]


def _upload_and_validate(client: TestClient, fname: str, content: bytes, ctype: str = "text/csv"):
    fid = _upload(client, fname, content, ctype)
    val = client.post(f"/api/v1/files/{fid}/validate")
    assert val.status_code == 200
    return fid, val.json()


# ── File Processing History Tests (1..5) ──────────────────────────────────────
def test_file_history_validated_unvalidated_and_honest_statuses(client_and_db):
    client, _ = client_and_db
    csv_ok = (
        b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\n"
        b"T1,BUYER_1,SELLER_1,2026-12-01,SKU1,10\n"
        b"T2,BUYER_1,SELLER_1,2026-12-01,SKU2,20\n"
    )
    csv_unval = b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\nT3,B1,S1,2026-12-01,SKU3,5\n"

    fid_ok, _ = _upload_and_validate(client, "valid_orders.csv", csv_ok)
    # Re-validate to prove validation_run_count preserves historical runs
    client.post(f"/api/v1/files/{fid_ok}/validate")
    fid_unval = _upload(client, "unvalidated_orders.csv", csv_unval)

    resp = client.get("/api/v1/history/files")
    assert resp.status_code == 200
    data = resp.json()
    assert data["pagination"]["total"] == 2

    by_id = {item["file_id"]: item for item in data["items"]}
    ok_item = by_id[fid_ok]
    assert ok_item["original_filename"] == "valid_orders.csv"
    assert ok_item["upload_status"] == "STORED"
    assert ok_item["parsing_status"] == "NOT_TRACKED"
    assert ok_item["latest_validation_status"] == "PASSED"
    assert ok_item["latest_run_number"] == 2
    assert ok_item["validation_run_count"] == 2
    assert ok_item["extracted_transaction_count"] == 2
    assert ok_item["duplicate_status"] == "NO_DUPLICATES"

    unval_item = by_id[fid_unval]
    assert unval_item["upload_status"] == "STORED"
    assert unval_item["parsing_status"] == "NOT_TRACKED"
    assert unval_item["latest_validation_status"] == "NOT_VALIDATED"
    assert unval_item["validation_run_count"] == 0
    assert unval_item["extracted_transaction_count"] == 0
    assert unval_item["duplicate_status"] == "NOT_EVALUATED"


def test_file_history_filter_nonexistent_file_returns_empty_page(client_and_db):
    client, _ = client_and_db
    resp = client.get("/api/history/files?file_id=999999")
    assert resp.status_code == 200
    assert resp.json()["pagination"]["total"] == 0
    assert resp.json()["items"] == []


# ── Transaction History & Error Correlation Tests (6..11) ─────────────────────
def test_transaction_history_search_partner_scope_and_accurate_error_correlation(client_and_db):
    client, _ = client_and_db
    # Same file has TWO partners sharing TXN-SHARED, plus one valid and one multi-error row
    csv_f1 = (
        b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\n"
        b"TXN-SHARED,PARTNER_A,SELLER_1,2026-12-01,SKU1,10\n"
        b"TXN-SHARED,PARTNER_B,SELLER_2,2026-12-01,,-5\n"
    )
    csv_f2 = (
        b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\n"
        b"TXN-SHARED,PARTNER_A,SELLER_1,2026-12-01,SKU1,15\n"
    )

    fid1, _ = _upload_and_validate(client, "f1_partners.csv", csv_f1)
    fid2, _ = _upload_and_validate(client, "f2_partners.csv", csv_f2)

    # Search by transaction_id preserves all 3 rows across partners & files
    all_shared = client.get("/api/v1/history/transactions?transaction_id=txn-shared")
    assert all_shared.status_code == 200
    assert all_shared.json()["pagination"]["total"] == 3

    # Filter by PARTNER_A -> only Partner A rows (both VALID: 1 ORIGINAL_WITH_DUPLICATES, 1 DUPLICATE)
    pa_resp = client.get("/api/v1/history/transactions?sender_id=PARTNER_A&receiver_id=SELLER_1")
    assert pa_resp.status_code == 200
    pa_items = pa_resp.json()["items"]
    assert len(pa_items) == 2
    assert all(i["error_count"] == 0 for i in pa_items)
    statuses = {i["file_id"]: i["duplicate_status"] for i in pa_items}
    assert statuses[fid1] == "ORIGINAL_WITH_DUPLICATES"
    assert statuses[fid2] == "DUPLICATE"

    # Filter by PARTNER_B -> Partner B row has 2 validation errors (missing ProductID + negative Quantity)
    # and MUST NOT inherit Partner A's errors or duplicates!
    pb_resp = client.get("/api/v1/history/transactions?sender_id=PARTNER_B&receiver_id=SELLER_2")
    assert pb_resp.status_code == 200
    pb_items = pb_resp.json()["items"]
    assert len(pb_items) == 1
    assert pb_items[0]["validation_status"] == "INVALID"
    assert pb_items[0]["error_count"] == 2
    assert pb_items[0]["duplicate_status"] == "UNIQUE"

    # Detail view returns exact Partner B validation errors
    detail_resp = client.get(f"/api/v1/history/transactions/{pb_items[0]['transaction_record_id']}")
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert len(detail["validation_issues"]) == 2
    assert {e["error_code"] for e in detail["validation_issues"]} == {
        "PRODUCT_ID_REQUIRED",
        "QUANTITY_MUST_BE_POSITIVE",
    }

    # Missing transaction record returns 404
    assert client.get("/api/v1/history/transactions/999999").status_code == 404


# ── Duplicate History & No Join Inflation Tests (18..22) ──────────────────────
def test_duplicate_history_within_and_cross_file_from_either_file(client_and_db):
    client, _ = client_and_db
    csv_a = (
        b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\n"
        b"TXN-DUP,BUYER_X,SELLER_Y,2026-12-01,SKU1,10\n"
        b"TXN-DUP,BUYER_X,SELLER_Y,2026-12-01,SKU1,20\n"
    )
    csv_b = (
        b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\n"
        b"TXN-DUP,BUYER_X,SELLER_Y,2026-12-01,SKU1,30\n"
    )
    fid_a, _ = _upload_and_validate(client, "dup_a.csv", csv_a)
    fid_b, _ = _upload_and_validate(client, "dup_b.csv", csv_b)

    # Filter by File A -> gets BOTH the WITHIN_FILE duplicate inside File A AND CROSS_FILE duplicate from File B
    ha = client.get(f"/api/v1/history/duplicates?file_id={fid_a}")
    assert ha.status_code == 200
    assert ha.json()["pagination"]["total"] == 2
    assert {i["duplicate_type"] for i in ha.json()["items"]} == {"WITHIN_FILE", "CROSS_FILE"}

    # Filter by File B -> gets CROSS_FILE duplicate with exact filenames
    hb = client.get(f"/api/v1/history/duplicates?file_id={fid_b}")
    assert hb.status_code == 200
    assert hb.json()["pagination"]["total"] == 1
    item_b = hb.json()["items"][0]
    assert item_b["duplicate_type"] == "CROSS_FILE"
    assert item_b["original_filename"] == "dup_a.csv"
    assert item_b["duplicate_filename"] == "dup_b.csv"
    assert item_b["sender_id"] == "BUYER_X"
    assert item_b["receiver_id"] == "SELLER_Y"

    # File history duplicate_count must not inflate due to joins
    fh_a = client.get(f"/api/v1/history/files?file_id={fid_a}").json()["items"][0]
    assert fh_a["extracted_transaction_count"] == 2
    assert fh_a["duplicate_count"] == 2


# ── Filtering, Sorting, Pagination & Midnight Timezone Tests (23..29) ─────────
def test_timezone_midnight_date_range_parsing_and_filtering(client_and_db):
    client, db = client_and_db

    # Unit-check UTC offset normalization & inclusive midnight boundaries
    s_utc, e_utc = parse_utc_date_range("2026-12-01", "2026-12-01")
    assert s_utc == datetime(2026, 12, 1, 0, 0, 0, 0, tzinfo=timezone.utc)
    assert e_utc == datetime(2026, 12, 1, 23, 59, 59, 999999, tzinfo=timezone.utc)

    # 2026-12-02T01:00:00+05:30 equals 2026-12-01T19:30:00Z
    s_ist, _ = parse_utc_date_range("2026-12-02T01:00:00+05:30", None)
    assert s_ist == datetime(2026, 12, 1, 19, 30, 0, tzinfo=timezone.utc)

    csv_early = b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\nT-EARLY,S1,R1,2026-11-30,P1,5\n"
    csv_midnight = b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\nT-MID,S1,R1,2026-12-01,P2,10\n"
    fid1, _ = _upload_and_validate(client, "early.csv", csv_early)
    fid2, _ = _upload_and_validate(client, "midnight.csv", csv_midnight)

    # Pin timestamps right around UTC midnight boundaries
    uf1 = db.get(UploadedFile, fid1)
    uf2 = db.get(UploadedFile, fid2)
    uf1.created_at = datetime(2026, 11, 30, 23, 59, 59, tzinfo=timezone.utc)
    uf2.created_at = datetime(2026, 12, 1, 23, 59, 59, 500000, tzinfo=timezone.utc)
    db.commit()

    # Date-only filter for 2026-12-01 must exclude 23:59:59 on Nov 30 and include 23:59:59.500 on Dec 1
    dec1_files = client.get("/api/v1/history/files?start_date=2026-12-01&end_date=2026-12-01")
    assert dec1_files.status_code == 200
    assert dec1_files.json()["pagination"]["total"] == 1
    assert dec1_files.json()["items"][0]["file_id"] == fid2

    # Invalid date range & unsupported status filter return HTTP 400
    assert client.get("/api/v1/history/files?start_date=2026-12-05&end_date=2026-12-01").status_code == 400
    assert client.get("/api/v1/history/files?start_date=not-a-date").status_code == 400
    assert client.get("/api/v1/history/files?validation_status=BOGUS").status_code == 400
    assert client.get("/api/v1/history/transactions?duplicate_type=BOGUS").status_code == 400


def test_combined_filters_sorting_and_pagination_boundaries(client_and_db):
    client, _ = client_and_db
    csv_data = (
        b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\n"
        b"TX-1,BUYER_1,SELLER_1,2026-12-01,P1,10\n"
        b"TX-2,BUYER_1,SELLER_1,2026-12-01,P2,-2\n"
        b"TX-3,BUYER_1,SELLER_1,2026-12-01,P3,-5\n"
    )
    fid, _ = _upload_and_validate(client, "combo.csv", csv_data)

    # Combined filters: file_id + error_code + validation_status + sorting
    filtered = client.get(
        f"/api/v1/history/transactions?file_id={fid}&error_code=QUANTITY_MUST_BE_POSITIVE"
        f"&validation_status=INVALID&sort_by=transaction_id&sort_order=asc&page=1&page_size=1"
    )
    assert filtered.status_code == 200
    body = filtered.json()
    assert body["pagination"] == {
        "total": 2,
        "page": 1,
        "page_size": 1,
        "total_pages": 2,
    }
    assert body["items"][0]["transaction_id"] == "TX-2"

    page2 = client.get(
        f"/api/v1/history/transactions?file_id={fid}&error_code=QUANTITY_MUST_BE_POSITIVE"
        f"&validation_status=INVALID&sort_by=transaction_id&sort_order=asc&page=2&page_size=1"
    )
    assert page2.json()["items"][0]["transaction_id"] == "TX-3"

    # Past last page returns empty items cleanly
    page3 = client.get(
        f"/api/v1/history/transactions?file_id={fid}&page=3&page_size=5"
    )
    assert page3.status_code == 200
    assert page3.json()["items"] == []


# ── Read-Only Data Integrity Tests (30..31) ───────────────────────────────────
def test_history_queries_do_not_modify_or_insert_db_records(client_and_db):
    client, db = client_and_db
    csv_data = (
        b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\n"
        b"TXN-RO,S1,R1,2026-12-01,P1,10\n"
        b"TXN-RO,S1,R1,2026-12-01,P1,-1\n"
    )
    fid, _ = _upload_and_validate(client, "readonly.csv", csv_data)

    runs_before = len(db.execute(select(ValidationRun)).scalars().all())
    txs_before = len(db.execute(select(Transaction)).scalars().all())
    dups_before = len(db.execute(select(DuplicateRecord)).scalars().all())

    client.get("/api/v1/history/files")
    client.get("/api/v1/history/transactions")
    client.get(f"/api/v1/history/duplicates?file_id={fid}")

    assert len(db.execute(select(ValidationRun)).scalars().all()) == runs_before
    assert len(db.execute(select(Transaction)).scalars().all()) == txs_before
    assert len(db.execute(select(DuplicateRecord)).scalars().all()) == dups_before
