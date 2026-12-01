"""
tests/test_duplicate_api.py
───────────────────────────
Integration tests for Phase 8 duplicate detection across XML, CSV, JSON, and
ANSI X12 EDI 850 files, plus duplicate retrieval endpoints and rollback safety.
"""
import io
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.database.session import Base, get_db
from app.main import app
from app.models.duplicate_record import DuplicateRecord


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
    val = client.post(f"/api/files/{fid}/validate")
    assert val.status_code == 200
    return fid, val.json()


def test_cross_format_xml_and_json_duplicate_detection_and_retrieval_api(client_and_db):
    client, _ = client_and_db
    xml_bytes = b"""<Transactions>
        <Transaction>
            <TransactionID>ORD-500</TransactionID>
            <SenderID>ACME</SenderID>
            <ReceiverID>GLOBEX</ReceiverID>
            <TransactionDate>2026-12-01</TransactionDate>
            <ProductID>SKU-1</ProductID>
            <Quantity>25</Quantity>
        </Transaction>
    </Transactions>"""
    json_bytes = (
        b'{"transactions": ['
        b'{"transaction_id": "ORD-500", "sender_id": "ACME", "receiver_id": "GLOBEX", '
        b'"transaction_date": "2026-12-01", "product_id": "SKU-1", "quantity": 25},'
        b'{"transaction_id": "ORD-501", "sender_id": "ACME", "receiver_id": "GLOBEX", '
        b'"transaction_date": "2026-12-01", "product_id": "SKU-2", "quantity": 10}'
        b']}'
    )

    fid_xml, _ = _upload_and_validate(client, "orders.xml", xml_bytes, "application/xml")
    fid_json, json_val = _upload_and_validate(client, "orders.json", json_bytes, "application/json")

    assert json_val["duplicate_summary"] == {
        "total_transactions_examined": 2,
        "unique_transactions": 1,
        "duplicate_transactions": 1,
        "within_file_duplicates": 0,
        "cross_file_duplicates": 1,
        "skipped_missing_id": 0,
    }

    # Per-file retrieval endpoints (/api/files/{id}/duplicates & /api/v1/files/{id}/duplicates)
    r_file = client.get(f"/api/files/{fid_json}/duplicates")
    assert r_file.status_code == 200
    file_dup = r_file.json()
    assert file_dup["file_id"] == fid_json
    assert file_dup["summary"]["cross_file_duplicates"] == 1
    assert len(file_dup["duplicates"]) == 1
    assert file_dup["duplicates"][0]["original_file_id"] == fid_xml

    # Original file endpoint also exposes traceability to cross-file duplicate
    r_orig = client.get(f"/api/v1/files/{fid_xml}/duplicates")
    assert r_orig.status_code == 200
    assert len(r_orig.json()["duplicates"]) == 1

    # Global cross-file listing endpoint (/api/v1/duplicates & /api/duplicates)
    r_all = client.get("/api/v1/duplicates?duplicate_type=CROSS_FILE&transaction_id=ord-500")
    assert r_all.status_code == 200
    assert r_all.json()["total"] == 1
    assert r_all.json()["items"][0]["duplicate_transaction_id"] == "ORD-500"

    r_direct = client.get("/api/duplicates")
    assert r_direct.status_code == 200
    assert r_direct.json()["total"] == 1


def test_file_containing_only_duplicates_via_csv_api(client_and_db):
    client, _ = client_and_db
    csv_orig = b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\nD1,S,R,2026-12-01,P1,5\nD2,S,R,2026-12-01,P2,6\n"
    # Different byte content (updated quantities / row order) so upload SHA-256 differs,
    # while every transaction ID already exists in orig.csv.
    csv_all_dup = b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\nD2,S,R,2026-12-01,P2,60\nD1,S,R,2026-12-01,P1,50\n"

    _upload_and_validate(client, "orig.csv", csv_orig, "text/csv")
    _, res = _upload_and_validate(client, "all_dup.csv", csv_all_dup, "text/csv")

    assert res["duplicate_summary"]["total_transactions_examined"] == 2
    assert res["duplicate_summary"]["unique_transactions"] == 0
    assert res["duplicate_summary"]["duplicate_transactions"] == 2
    assert res["duplicate_summary"]["cross_file_duplicates"] == 2


def test_edi_850_multiline_and_cross_file_via_api(client_and_db):
    client, _ = client_and_db
    edi_1 = (
        b"ISA*00*          *00*          *ZZ*BUYER1        *ZZ*SELLER1       *261201*1200*U*00501*000000031*0*T*:~"
        b"GS*PO*BUYER1*SELLER1*20261201*1200*31*X*005010~"
        b"ST*850*0001~"
        b"BEG*00*SA*PO-EDI-850**20261201~"
        b"PO1*1*10*EA*5.00**BP*ITEM-1~"
        b"PO1*2*20*EA*6.00**BP*ITEM-2~"
        b"SE*5*0001~"
        b"GE*1*31~"
        b"IEA*1*000000031~"
    )
    edi_2 = (
        b"ISA*00*          *00*          *ZZ*BUYER1        *ZZ*SELLER1       *261201*1205*U*00501*000000032*0*T*:~"
        b"GS*PO*BUYER1*SELLER1*20261201*1205*32*X*005010~"
        b"ST*850*0001~"
        b"BEG*00*SA*PO-EDI-850**20261201~"
        b"PO1*1*15*EA*5.00**BP*ITEM-1~"
        b"SE*4*0001~"
        b"GE*1*32~"
        b"IEA*1*000000032~"
    )

    fid1, res1 = _upload_and_validate(client, "edi1.edi", edi_1, "application/octet-stream")
    # Two PO1 lines in one ST block must NOT flag within-file duplicates
    assert res1["duplicate_summary"]["unique_transactions"] == 2
    assert res1["duplicate_summary"]["duplicate_transactions"] == 0

    _, res2 = _upload_and_validate(client, "edi2.edi", edi_2, "application/octet-stream")
    assert res2["duplicate_summary"]["cross_file_duplicates"] == 1
    assert res2["duplicates"][0]["original_file_id"] == fid1


def test_get_duplicates_missing_file_returns_404(client_and_db):
    client, _ = client_and_db
    resp = client.get("/api/files/999999/duplicates")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "NOT_FOUND"


def test_rollback_when_duplicate_persistence_fails(client_and_db, monkeypatch):
    client, db = client_and_db
    csv_data = (
        b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\n"
        b"TXN-RB,S1,R1,2026-12-01,P1,10\n"
        b"TXN-RB,S1,R1,2026-12-01,P1,10\n"
    )
    up = client.post("/api/files/upload", files={"file": ("rb.csv", io.BytesIO(csv_data), "text/csv")})
    fid = up.json()["file"]["id"]

    def fail_commit():
        raise SQLAlchemyError("Simulated DB commit failure during duplicate persistence")

    monkeypatch.setattr(db, "commit", fail_commit)
    resp = client.post(f"/api/files/{fid}/validate")
    assert resp.status_code == 500
    assert resp.json()["error"]["code"] == "DATABASE_PERSISTENCE_ERROR"
