"""
tests/test_parsing_api.py
─────────────────────────
Integration tests for file parsing API endpoints (Phase 5, Section 12.E).
Verifies:
  1. Parsing uploaded XML file by file ID
  2. Parsing uploaded CSV file by file ID
  3. Parsing uploaded JSON file by file ID
  4. Nonexistent file ID returns 404
  5. Unsupported formats (EDI, TXT) rejected with 400
  6. Missing physical storage file returns 404
  7. Phase 4 upload API continues functioning
  8. Phase 4 file retrieval endpoints continue functioning
  9. Parsing does not alter the original uploaded file on disk
 10. Parsing does not create duplicate upload records
"""
import io
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.database.session import Base, get_db
from app.main import app
from app.models.uploaded_file import UploadedFile


@pytest.fixture
def client_and_db(tmp_path, monkeypatch):
    """Isolated database and temporary upload directory fixture."""
    test_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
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
        yield client, session, tmp_path

    app.dependency_overrides.clear()
    session.close()
    Base.metadata.drop_all(bind=test_engine)
    test_engine.dispose()


# ── Test 1: Parse uploaded XML file by file ID ────────────────────────────────
def test_parse_uploaded_xml_file(client_and_db):
    client, db, tmp_path = client_and_db
    xml_data = b"""<Transactions>
        <Transaction>
            <TransactionID>TXN-XML-01</TransactionID>
            <SenderID>CO_A</SenderID>
            <Quantity>50</Quantity>
        </Transaction>
    </Transactions>"""
    up_resp = client.post("/api/files/upload", files={"file": ("test.xml", io.BytesIO(xml_data), "application/xml")})
    file_id = up_resp.json()["file"]["id"]

    # Parse via direct endpoint /api/files/{id}/parse
    parse_resp = client.post(f"/api/files/{file_id}/parse")
    assert parse_resp.status_code == 200
    data = parse_resp.json()
    assert data["status"] == "SUCCESS"
    assert data["file_format"] == "XML"
    assert data["total_transactions"] == 1
    assert data["transactions"][0]["transaction_id"] == "TXN-XML-01"

    # Also test versioned endpoint /api/v1/files/{id}/parse
    v1_parse_resp = client.post(f"/api/v1/files/{file_id}/parse")
    assert v1_parse_resp.status_code == 200
    assert v1_parse_resp.json()["status"] == "SUCCESS"


# ── Test 2: Parse uploaded CSV file by file ID ────────────────────────────────
def test_parse_uploaded_csv_file(client_and_db):
    client, db, tmp_path = client_and_db
    csv_data = b"TransactionID,SenderID,Quantity\nTXN-CSV-01,CO_B,120\nTXN-CSV-02,CO_C,250\n"
    up_resp = client.post("/api/files/upload", files={"file": ("test.csv", io.BytesIO(csv_data), "text/csv")})
    file_id = up_resp.json()["file"]["id"]

    parse_resp = client.post(f"/api/files/{file_id}/parse")
    assert parse_resp.status_code == 200
    data = parse_resp.json()
    assert data["status"] == "SUCCESS"
    assert data["file_format"] == "CSV"
    assert data["total_transactions"] == 2
    assert [t["transaction_id"] for t in data["transactions"]] == ["TXN-CSV-01", "TXN-CSV-02"]


# ── Test 3: Parse uploaded JSON file by file ID ───────────────────────────────
def test_parse_uploaded_json_file(client_and_db):
    client, db, tmp_path = client_and_db
    json_data = b'{"transactions": [{"transaction_id": "TXN-JSON-01", "quantity": 75}]}'
    up_resp = client.post("/api/files/upload", files={"file": ("test.json", io.BytesIO(json_data), "application/json")})
    file_id = up_resp.json()["file"]["id"]

    parse_resp = client.post(f"/api/files/{file_id}/parse")
    assert parse_resp.status_code == 200
    data = parse_resp.json()
    assert data["status"] == "SUCCESS"
    assert data["file_format"] == "JSON"
    assert data["total_transactions"] == 1
    assert data["transactions"][0]["transaction_id"] == "TXN-JSON-01"


# ── Test 4: Unknown file ID returns 404 ───────────────────────────────────────
def test_parse_nonexistent_file_id(client_and_db):
    client, db, tmp_path = client_and_db
    parse_resp = client.post("/api/files/999999/parse")
    assert parse_resp.status_code == 404
    data = parse_resp.json()
    assert data["success"] is False
    assert data["error"]["code"] == "NOT_FOUND"


# ── Test 5: Reject arbitrary non-EDI TXT files ─────────────────────────────
def test_parse_arbitrary_txt_file_rejected(client_and_db):
    client, db, tmp_path = client_and_db
    # Upload non-EDI TXT file
    txt_content = b"Some random logs or meeting notes without ISA header."
    up_resp = client.post("/api/files/upload", files={"file": ("notes.txt", io.BytesIO(txt_content), "text/plain")})
    file_id = up_resp.json()["file"]["id"]

    # Parsing arbitrary non-EDI TXT must be rejected with 400 Bad Request
    parse_resp = client.post(f"/api/files/{file_id}/parse")
    assert parse_resp.status_code == 400
    data = parse_resp.json()
    assert data["success"] is False
    assert data["error"]["code"] == "BAD_REQUEST"
    assert "ISA" in data["error"]["message"]


# ── Test 6: Missing physical file on disk returns 404 ─────────────────────────
def test_parse_missing_physical_file(client_and_db):
    client, db, tmp_path = client_and_db
    xml_data = b"<Transactions><Transaction><TransactionID>T1</Transaction></Transaction></Transactions>"
    up_resp = client.post("/api/files/upload", files={"file": ("missing.xml", io.BytesIO(xml_data), "application/xml")})
    file_id = up_resp.json()["file"]["id"]
    stored_name = up_resp.json()["file"]["stored_filename"]

    # Manually delete the physical file on disk to simulate server data loss
    physical_path = tmp_path / stored_name
    if physical_path.exists():
        physical_path.unlink()

    parse_resp = client.post(f"/api/files/{file_id}/parse")
    assert parse_resp.status_code == 404
    assert parse_resp.json()["error"]["code"] == "NOT_FOUND"


# ── Test 7: Phase 4 upload API still works ────────────────────────────────────
def test_phase_4_upload_still_works(client_and_db):
    client, db, tmp_path = client_and_db
    data = b'{"transactions": [{"transaction_id": "P4_CHECK"}]}'
    up_resp = client.post("/api/files/upload", files={"file": ("p4.json", io.BytesIO(data), "application/json")})
    assert up_resp.status_code == 201
    assert up_resp.json()["success"] is True


# ── Test 8: Phase 4 file retrieval still works ────────────────────────────────
def test_phase_4_retrieval_still_works(client_and_db):
    client, db, tmp_path = client_and_db
    data = b"TransactionID\nRETRIEVE_CHECK\n"
    up_resp = client.post("/api/files/upload", files={"file": ("get.csv", io.BytesIO(data), "text/csv")})
    file_id = up_resp.json()["file"]["id"]

    get_resp = client.get(f"/api/files/{file_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["id"] == file_id

    list_resp = client.get("/api/files")
    assert list_resp.status_code == 200
    assert list_resp.json()["total"] >= 1


# ── Test 9: Parsing does not alter the original uploaded file on disk ─────────
def test_parsing_does_not_alter_original_file(client_and_db):
    client, db, tmp_path = client_and_db
    xml_data = b"<Transactions><Transaction><TransactionID>TXN_UNALTERED</TransactionID></Transaction></Transactions>"
    up_resp = client.post("/api/files/upload", files={"file": ("unaltered.xml", io.BytesIO(xml_data), "application/xml")})
    file_id = up_resp.json()["file"]["id"]
    stored_name = up_resp.json()["file"]["stored_filename"]

    physical_path = tmp_path / stored_name
    before_bytes = physical_path.read_bytes()

    client.post(f"/api/files/{file_id}/parse")

    after_bytes = physical_path.read_bytes()
    assert before_bytes == after_bytes


# ── Test 10: Parsing does not create duplicate upload records ─────────────────
def test_parsing_does_not_create_duplicate_records(client_and_db):
    client, db, tmp_path = client_and_db
    csv_data = b"TransactionID\nTXN_NODUP\n"
    up_resp = client.post("/api/files/upload", files={"file": ("nodup.csv", io.BytesIO(csv_data), "text/csv")})
    file_id = up_resp.json()["file"]["id"]

    records_before = db.execute(select(UploadedFile)).scalars().all()

    # Call parse multiple times
    client.post(f"/api/files/{file_id}/parse")
    client.post(f"/api/files/{file_id}/parse")

    records_after = db.execute(select(UploadedFile)).scalars().all()
    assert len(records_before) == len(records_after)
