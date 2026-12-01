"""
tests/test_troubleshooting_api.py
─────────────────────────────────
Integration tests for Phase 9 Transaction Troubleshooting Engine API endpoints,
PostgreSQL/SQLite read-only querying, cross-file original/duplicate retrieval,
transaction-level correlation, NOT_VALIDATED handling, and fallback safety.
"""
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
from app.models.validation_error import ValidationError
from app.models.validation_run import ValidationRun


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


def _upload_and_validate(client: TestClient, fname: str, content: bytes, ctype: str):
    up = client.post("/api/files/upload", files={"file": (fname, io.BytesIO(content), ctype)})
    assert up.status_code == 201
    fid = up.json()["file"]["id"]
    val = client.post(f"/api/v1/files/{fid}/validate")
    assert val.status_code == 200
    return fid, val.json()


def test_unvalidated_file_returns_not_validated_status(client_and_db):
    client, _ = client_and_db
    csv_data = b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\nT1,S1,R1,2026-12-01,P1,10\n"
    up = client.post("/api/files/upload", files={"file": ("unval.csv", io.BytesIO(csv_data), "text/csv")})
    assert up.status_code == 201
    fid = up.json()["file"]["id"]

    resp = client.get(f"/api/v1/files/{fid}/troubleshoot")
    assert resp.status_code == 200
    body = resp.json()
    assert body["file_id"] == fid
    assert body["troubleshooting_status"] == "NOT_VALIDATED"
    assert body["validation_run_id"] is None
    assert body["items"] == []
    assert body["summary"]["total_items"] == 0


def test_valid_file_returns_healthy_status(client_and_db):
    client, _ = client_and_db
    json_bytes = (
        b'{"transactions": [{"transaction_id": "TXN-OK", "sender_id": "BUYER_1", '
        b'"receiver_id": "SELLER_1", "transaction_date": "2026-12-01", '
        b'"product_id": "SKU-1", "quantity": 10}]}'
    )
    fid, val = _upload_and_validate(client, "healthy.json", json_bytes, "application/json")

    resp = client.get(f"/api/files/{fid}/troubleshoot")
    assert resp.status_code == 200
    body = resp.json()
    assert body["troubleshooting_status"] == "HEALTHY"
    assert body["validation_run_id"] == val["validation_run_id"]
    assert body["summary"]["total_items"] == 0


def test_file_and_run_troubleshooting_with_errors_warnings_and_within_file_duplicate(client_and_db):
    client, db = client_and_db
    csv_bytes = (
        b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\n"
        b"TXN-1,SAME_CO,SAME_CO,2026-12-01,SKU-1,10\n"
        b"TXN-1,SAME_CO,SAME_CO,2026-12-01,SKU-1,-5\n"
    )
    fid, val = _upload_and_validate(client, "mixed_issues.csv", csv_bytes, "text/csv")
    run_id = val["validation_run_id"]

    # File endpoint + run endpoint
    f_resp = client.get(f"/api/v1/files/{fid}/troubleshoot")
    r_resp = client.get(f"/api/v1/troubleshooting/runs/{run_id}")
    assert f_resp.status_code == 200
    assert r_resp.status_code == 200
    body = f_resp.json()
    assert body == r_resp.json()

    assert body["troubleshooting_status"] == "ISSUES_FOUND"
    assert body["summary"] == {
        "total_items": 4,       # 1 ERROR (-5) + 2 WARNING (SAME_SENDER_AND_RECEIVER) + 1 WITHIN_FILE duplicate
        "error_count": 1,
        "warning_count": 2,
        "duplicate_count": 1,
        "matched_rule_count": 4,
        "fallback_count": 0,
    }
    classifications = [i["classification"] for i in body["items"]]
    assert classifications.count("ERROR") == 1
    assert classifications.count("WARNING") == 2
    assert classifications.count("DUPLICATE") == 1

    # Verify read-only integrity: persisted DB rows untouched
    assert db.execute(select(ValidationRun)).scalars().all()[0].id == run_id
    assert len(db.execute(select(ValidationError)).scalars().all()) == 3
    assert len(db.execute(select(DuplicateRecord)).scalars().all()) == 1


def test_cross_file_duplicate_retrievable_from_both_original_and_duplicate_files(client_and_db):
    client, _ = client_and_db
    xml_a = b"""<Transactions>
        <Transaction>
            <TransactionID>ORD-900</TransactionID>
            <SenderID>ACME</SenderID>
            <ReceiverID>GLOBEX</ReceiverID>
            <TransactionDate>2026-12-01</TransactionDate>
            <ProductID>SKU-1</ProductID>
            <Quantity>20</Quantity>
        </Transaction>
    </Transactions>"""
    xml_b = b"""<Transactions>
        <Transaction>
            <TransactionID>ORD-900</TransactionID>
            <SenderID>ACME</SenderID>
            <ReceiverID>GLOBEX</ReceiverID>
            <TransactionDate>2026-12-01</TransactionDate>
            <ProductID>SKU-1</ProductID>
            <Quantity>30</Quantity>
        </Transaction>
    </Transactions>"""

    fid_a, _ = _upload_and_validate(client, "file_a.xml", xml_a, "application/xml")
    fid_b, _ = _upload_and_validate(client, "file_b.xml", xml_b, "application/xml")

    # Troubleshoot ORIGINAL file A -> surfaces CROSS_FILE context as role ORIGINAL
    resp_a = client.get(f"/api/v1/files/{fid_a}/troubleshoot")
    assert resp_a.status_code == 200
    body_a = resp_a.json()
    assert body_a["troubleshooting_status"] == "ISSUES_FOUND"
    assert body_a["summary"]["duplicate_count"] == 1
    assert body_a["items"][0]["error_code"] == "CROSS_FILE"
    assert body_a["items"][0]["duplicate_context"]["role_in_issue"] == "ORIGINAL"
    assert body_a["items"][0]["duplicate_context"]["original_file_id"] == fid_a
    assert body_a["items"][0]["duplicate_context"]["duplicate_file_id"] == fid_b

    # Troubleshoot DUPLICATE file B -> surfaces CROSS_FILE context as role DUPLICATE
    resp_b = client.get(f"/api/v1/files/{fid_b}/troubleshoot")
    assert resp_b.status_code == 200
    body_b = resp_b.json()
    assert body_b["summary"]["duplicate_count"] == 1
    assert body_b["items"][0]["error_code"] == "CROSS_FILE"
    assert body_b["items"][0]["duplicate_context"]["role_in_issue"] == "DUPLICATE"


def test_transaction_level_troubleshooting_uses_original_and_duplicate_record_ids_and_edi_lines(client_and_db):
    client, db = client_and_db
    # 1. Within-file CSV duplicate: row 1 (original) and row 2 (duplicate)
    csv_bytes = (
        b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\n"
        b"TXN-ROW,BUYER_1,SELLER_1,2026-12-01,P1,10\n"
        b"TXN-ROW,BUYER_1,SELLER_1,2026-12-01,P1,10\n"
    )
    fid_csv, _ = _upload_and_validate(client, "rows.csv", csv_bytes, "text/csv")
    csv_txs = db.execute(
        select(Transaction)
        .where(Transaction.uploaded_file_id == fid_csv)
        .order_by(Transaction.id.asc())
    ).scalars().all()
    assert len(csv_txs) == 2

    orig_tx_resp = client.get(f"/api/v1/troubleshooting/transactions/{csv_txs[0].id}")
    dup_tx_resp = client.get(f"/api/v1/troubleshooting/transactions/{csv_txs[1].id}")
    assert orig_tx_resp.status_code == 200
    assert dup_tx_resp.status_code == 200
    assert orig_tx_resp.json()["items"][0]["duplicate_context"]["role_in_issue"] == "ORIGINAL"
    assert dup_tx_resp.json()["items"][0]["duplicate_context"]["role_in_issue"] == "DUPLICATE"

    # 2. Multi-line EDI 850: line 1 valid, line 2 negative quantity
    edi_bytes = (
        b"ISA*00*          *00*          *ZZ*BUYER1        *ZZ*SELLER1       *261201*1200*U*00501*000000044*0*T*:~"
        b"GS*PO*BUYER1*SELLER1*20261201*1200*44*X*005010~"
        b"ST*850*0001~"
        b"BEG*00*SA*PO-850-TRB**20261201~"
        b"PO1*1*25*EA*10.00**BP*ITEM-OK~"
        b"PO1*2*-10*EA*10.00**BP*ITEM-BAD~"
        b"SE*5*0001~"
        b"GE*1*44~"
        b"IEA*1*000000044~"
    )
    fid_edi, _ = _upload_and_validate(client, "po850.edi", edi_bytes, "application/octet-stream")
    edi_txs = db.execute(
        select(Transaction)
        .where(Transaction.uploaded_file_id == fid_edi)
        .order_by(Transaction.id.asc())
    ).scalars().all()
    assert len(edi_txs) == 2

    line1_resp = client.get(f"/api/troubleshooting/transactions/{edi_txs[0].id}")
    line2_resp = client.get(f"/api/troubleshooting/transactions/{edi_txs[1].id}")
    assert line1_resp.json()["troubleshooting_status"] == "HEALTHY"
    assert line2_resp.json()["troubleshooting_status"] == "ISSUES_FOUND"
    assert line2_resp.json()["items"][0]["error_code"] == "QUANTITY_MUST_BE_POSITIVE"
    assert line2_resp.json()["items"][0]["source_location"] == "PO1 line 2"


def test_unsupported_error_code_persisted_in_db_handled_via_api(client_and_db):
    client, db = client_and_db
    csv_bytes = b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\nT-FB,S1,R1,2026-12-01,P1,10\n"
    fid, val = _upload_and_validate(client, "fb.csv", csv_bytes, "text/csv")

    db.add(
        ValidationError(
            validation_run_id=val["validation_run_id"],
            transaction_id="T-FB",
            error_code="FUTURE_CUSTOM_ERR",
            error_category="BUSINESS_RULE",
            severity="ERROR",
            field_name="custom_field",
            description="Custom future validation error.",
        )
    )
    db.commit()

    resp = client.get(f"/api/v1/files/{fid}/troubleshoot")
    assert resp.status_code == 200
    body = resp.json()
    assert body["summary"]["fallback_count"] == 1
    assert body["items"][0]["rule_match_status"] == "FALLBACK"
    assert body["items"][0]["error_code"] == "FUTURE_CUSTOM_ERR"


def test_troubleshooting_catalog_and_missing_resource_404s(client_and_db):
    client, _ = client_and_db
    cat_v1 = client.get("/api/v1/troubleshooting/rules")
    cat_direct = client.get("/api/troubleshooting/rules")
    assert cat_v1.status_code == 200
    assert cat_direct.status_code == 200
    assert cat_v1.json()["total_rules"] >= 13

    assert client.get("/api/v1/files/999999/troubleshoot").status_code == 404
    assert client.get("/api/v1/troubleshooting/runs/999999").status_code == 404
    assert client.get("/api/v1/troubleshooting/transactions/999999").status_code == 404
