"""
tests/test_duplicate_cross_file.py
──────────────────────────────────
Tests for Phase 8 cross-file duplicate detection, composite partner-scoped
identity, multi-file chains (3+ files), original record preservation,
re-validation idempotency, and concurrency handling.
"""
from concurrent.futures import ThreadPoolExecutor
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
from app.schemas.transaction import CommonTransaction
from app.services.duplicate_service import _advisory_lock_key, duplicate_service


@pytest.fixture
def client_and_db(tmp_path, monkeypatch):
    """Isolated SQLite database with FK enforcement and temp upload directory."""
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
        yield client, session, TestingSession

    app.dependency_overrides.clear()
    session.close()
    Base.metadata.drop_all(bind=test_engine)
    test_engine.dispose()


def _upload_and_validate(client: TestClient, filename: str, content: bytes, ctype: str = "text/csv"):
    up = client.post("/api/files/upload", files={"file": (filename, io.BytesIO(content), ctype)})
    assert up.status_code == 201
    fid = up.json()["file"]["id"]
    val = client.post(f"/api/v1/files/{fid}/validate")
    assert val.status_code == 200
    return fid, val.json()


def test_cross_file_duplicate_preserves_original_record(client_and_db):
    client, db, _ = client_and_db
    file_a = (
        b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\n"
        b"TXN001,BUYER_A,SUPPLIER_1,2026-12-01,PROD101,10\n"
        b"TXN002,BUYER_A,SUPPLIER_1,2026-12-01,PROD102,20\n"
    )
    file_b = (
        b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\n"
        b"TXN004,BUYER_A,SUPPLIER_1,2026-12-01,PROD104,15\n"
        b"TXN002,BUYER_A,SUPPLIER_1,2026-12-01,PROD102,99\n"
    )

    fid_a, res_a = _upload_and_validate(client, "file_a.csv", file_a)
    assert res_a["duplicate_summary"]["unique_transactions"] == 2
    assert res_a["duplicate_summary"]["duplicate_transactions"] == 0

    orig_txn002 = db.execute(
        select(Transaction).where(
            Transaction.uploaded_file_id == fid_a,
            Transaction.transaction_id == "TXN002",
        )
    ).scalar_one()
    orig_qty_before = orig_txn002.quantity

    fid_b, res_b = _upload_and_validate(client, "file_b.csv", file_b)
    dup_sum_b = res_b["duplicate_summary"]
    assert dup_sum_b["total_transactions_examined"] == 2
    assert dup_sum_b["unique_transactions"] == 1
    assert dup_sum_b["duplicate_transactions"] == 1
    assert dup_sum_b["cross_file_duplicates"] == 1
    assert dup_sum_b["within_file_duplicates"] == 0

    dup_item = res_b["duplicates"][0]
    assert dup_item["duplicate_type"] == "CROSS_FILE"
    assert dup_item["original_transaction_id"] == "TXN002"
    assert dup_item["duplicate_transaction_id"] == "TXN002"
    assert dup_item["original_transaction_record_id"] == orig_txn002.id
    assert dup_item["original_file_id"] == fid_a
    assert dup_item["duplicate_file_id"] == fid_b
    assert dup_item["duplicate_transaction_record_id"] is not None
    assert dup_item["duplicate_transaction_record_id"] != orig_txn002.id

    # Original record in File A must remain untouched
    db.refresh(orig_txn002)
    assert orig_txn002.quantity == orig_qty_before
    assert orig_txn002.uploaded_file_id == fid_a


def test_distinct_transaction_ids_across_files_have_zero_duplicates(client_and_db):
    client, _, _ = client_and_db
    f1 = b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\nTXN-10,S1,R1,2026-12-01,P1,5\n"
    f2 = b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\nTXN-20,S1,R1,2026-12-01,P2,8\n"

    _, r1 = _upload_and_validate(client, "u1.csv", f1)
    _, r2 = _upload_and_validate(client, "u2.csv", f2)
    assert r1["duplicate_summary"]["duplicate_transactions"] == 0
    assert r2["duplicate_summary"]["duplicate_transactions"] == 0


def test_different_trading_partners_same_tx_id_across_files_not_duplicate(client_and_db):
    client, _, _ = client_and_db
    f1 = b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\nPO-1001,PARTNER_ALPHA,SUPPLIER_1,2026-12-01,P1,5\n"
    f2 = b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\nPO-1001,PARTNER_BETA,SUPPLIER_2,2026-12-01,P1,5\n"

    _, r1 = _upload_and_validate(client, "alpha.csv", f1)
    _, r2 = _upload_and_validate(client, "beta.csv", f2)
    assert r1["duplicate_summary"]["duplicate_transactions"] == 0
    assert r2["duplicate_summary"]["duplicate_transactions"] == 0


def test_three_files_with_repeated_tx_id_all_reference_earliest_original(client_and_db):
    client, db, _ = client_and_db
    f1 = b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\nTXN-3X,BUYER,SELLER,2026-12-01,SKU1,10\n"
    f2 = b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\nTXN-3X,BUYER,SELLER,2026-12-01,SKU1,11\n"
    f3 = b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\n txn-3x ,buyer,seller,2026-12-01,SKU1,12\n"

    fid1, _ = _upload_and_validate(client, "f1.csv", f1)
    fid2, r2 = _upload_and_validate(client, "f2.csv", f2)
    fid3, r3 = _upload_and_validate(client, "f3.csv", f3)

    orig_tx = db.execute(
        select(Transaction).where(Transaction.uploaded_file_id == fid1)
    ).scalar_one()

    assert r2["duplicates"][0]["original_file_id"] == fid1
    assert r2["duplicates"][0]["original_transaction_record_id"] == orig_tx.id
    assert r2["duplicates"][0]["duplicate_file_id"] == fid2

    assert r3["duplicates"][0]["original_file_id"] == fid1
    assert r3["duplicates"][0]["original_transaction_record_id"] == orig_tx.id
    assert r3["duplicates"][0]["duplicate_file_id"] == fid3


def test_revalidation_does_not_create_redundant_duplicate_records(client_and_db):
    client, db, _ = client_and_db
    f1 = (
        b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\n"
        b"TXN-R1,S1,R1,2026-12-01,P1,10\n"
        b"TXN-R1,S1,R1,2026-12-01,P1,10\n"
    )
    fid, r1 = _upload_and_validate(client, "reval.csv", f1)
    assert r1["run_number"] == 1
    assert r1["duplicate_summary"]["within_file_duplicates"] == 1

    # Re-validate twice more
    r2 = client.post(f"/api/v1/files/{fid}/validate").json()
    r3 = client.post(f"/api/v1/files/{fid}/validate").json()
    assert r2["run_number"] == 2
    assert r3["run_number"] == 3
    assert r2["duplicate_summary"]["within_file_duplicates"] == 1
    assert r3["duplicate_summary"]["within_file_duplicates"] == 1

    # Must still have exactly 1 DuplicateRecord row and 2 Transaction rows for this file
    dup_rows = db.execute(
        select(DuplicateRecord).where(DuplicateRecord.duplicate_file_id == fid)
    ).scalars().all()
    tx_rows = db.execute(
        select(Transaction).where(Transaction.uploaded_file_id == fid)
    ).scalars().all()
    assert len(dup_rows) == 1
    assert len(tx_rows) == 2


def test_fetch_cross_file_originals_filters_out_mismatched_partners(client_and_db):
    client, db, _ = client_and_db
    f1 = (
        b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\n"
        b"SHARED-ID,PARTNER_A,SUPPLIER_1,2026-12-01,P1,10\n"
    )
    fid1, _ = _upload_and_validate(client, "p_orig.csv", f1)

    query_txs = [
        CommonTransaction(
            transaction_id="SHARED-ID",
            sender_id="PARTNER_B",
            receiver_id="SUPPLIER_1",
            transaction_date="2026-12-01",
            product_id="P1",
            quantity=10,
        ),
        CommonTransaction(
            transaction_id="shared-id",
            sender_id="partner_a",
            receiver_id="supplier_1",
            transaction_date="2026-12-01",
            product_id="P1",
            quantity=10,
        ),
    ]
    found = duplicate_service.fetch_cross_file_originals(
        db=db,
        current_file_id=fid1 + 1,
        transactions=query_txs,
    )
    assert ("PARTNER_B", "SUPPLIER_1", "SHARED-ID") not in found
    assert ("PARTNER_A", "SUPPLIER_1", "SHARED-ID") in found


def test_revalidation_does_not_suppress_distinct_partner_combinations_sharing_tx_id(client_and_db):
    client, db, _ = client_and_db
    # File 1 establishes TXN-900 for TWO different partner pairs
    f1 = (
        b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\n"
        b"TXN-900,BUYER_1,SELLER_A,2026-12-01,P1,10\n"
        b"TXN-900,BUYER_2,SELLER_B,2026-12-01,P1,20\n"
    )
    # File 2 repeats TXN-900 for BOTH distinct partner pairs
    f2 = (
        b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\n"
        b"TXN-900,BUYER_1,SELLER_A,2026-12-01,P1,15\n"
        b"TXN-900,BUYER_2,SELLER_B,2026-12-01,P1,25\n"
    )
    _upload_and_validate(client, "multi_partner_1.csv", f1)
    fid2, r1 = _upload_and_validate(client, "multi_partner_2.csv", f2)
    assert r1["duplicate_summary"]["cross_file_duplicates"] == 2
    assert len(r1["duplicates"]) == 2

    # Re-validate File 2 -> must preserve BOTH distinct DuplicateRecord rows (no suppression)
    r2 = client.post(f"/api/v1/files/{fid2}/validate").json()
    assert r2["run_number"] == 2
    assert r2["duplicate_summary"]["cross_file_duplicates"] == 2
    assert len(r2["duplicates"]) == 2
    persisted = db.execute(
        select(DuplicateRecord).where(DuplicateRecord.duplicate_file_id == fid2)
    ).scalars().all()
    assert len(persisted) == 2


def test_concurrent_uploads_with_same_transaction_id_handled_safely(tmp_path, monkeypatch):
    """
    Runs two concurrent upload+validate requests on a thread-safe file-backed SQLite DB
    containing the same transaction_id and verifies deterministic advisory lock key
    for the complete composite identity plus consistent duplicate detection.
    """
    assert _advisory_lock_key(("S1", "R1", "TXN-CONC-1")) == _advisory_lock_key(("S1", "R1", "TXN-CONC-1"))
    assert _advisory_lock_key(("S1", "R1", "TXN-CONC-1")) != _advisory_lock_key(("S2", "R2", "TXN-CONC-1"))
    assert _advisory_lock_key(("S1", "R1", "TXN-CONC-1")) != _advisory_lock_key(("S1", "R1", "TXN-CONC-2"))

    db_file = tmp_path / "concurrent_test.db"
    conc_engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    Base.metadata.create_all(bind=conc_engine)
    ConcSession = sessionmaker(bind=conc_engine, autoflush=False, autocommit=False)

    def override_get_db():
        s = ConcSession()
        try:
            yield s
        finally:
            s.close()

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    app.dependency_overrides[get_db] = override_get_db

    try:
        csv_a = b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\nTXN-CONC,S1,R1,2026-12-01,P1,10\n"
        csv_b = b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\nTXN-CONC,S1,R1,2026-12-01,P1,15\n"

        def worker(payload_tuple):
            fname, data = payload_tuple
            with TestClient(app) as c:
                up = c.post("/api/files/upload", files={"file": (fname, io.BytesIO(data), "text/csv")})
                assert up.status_code == 201
                fid = up.json()["file"]["id"]
                val = c.post(f"/api/files/{fid}/validate")
                assert val.status_code == 200
                return val.json()

        with ThreadPoolExecutor(max_workers=2) as pool:
            res_list = list(pool.map(worker, [("conc_a.csv", csv_a), ("conc_b.csv", csv_b)]))

        dup_totals = sum(r["duplicate_summary"]["cross_file_duplicates"] for r in res_list)
        # Depending on commit ordering, at least the second committer detects cross-file duplicate cleanly
        assert dup_totals >= 1
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=conc_engine)
        conc_engine.dispose()
