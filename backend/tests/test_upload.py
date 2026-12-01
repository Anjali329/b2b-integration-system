"""
tests/test_upload.py
────────────────────
Comprehensive test suite for Phase 4: File Upload Module.

Verifies:
  1. XML file upload success (.xml)
  2. CSV file upload success (.csv)
  3. JSON file upload success (.json)
  4. EDI file upload success (.edi)
  5. TXT file upload success (.txt)
  6. Rejection of unsupported extensions (HTTP 400)
  7. Rejection of empty files (0 bytes) (HTTP 400)
  8. Rejection of oversized files exceeding limit (HTTP 413)
  9. Duplicate file upload detection & rejection (HTTP 409 Conflict)
 10. Safe filename generation (UUID) and path traversal prevention
 11. Accurate SHA-256 calculation
 12. File listing API (GET /api/files & /api/v1/files)
 13. File metadata by ID (GET /api/files/{id})
 14. Nonexistent file metadata (HTTP 404)
 15. Automatic disk cleanup when database persistence fails
"""
import hashlib
import io
from pathlib import Path
from unittest.mock import patch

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
    """
    Sets up an isolated in-memory SQLite database and redirects the
    upload directory to a temporary folder for testing.
    """
    # Create isolated in-memory SQLite database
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

    # Redirect upload folder to pytest tmp_path
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    app.dependency_overrides[get_db] = override_get_db

    with TestClient(app) as client:
        yield client, session, tmp_path

    app.dependency_overrides.clear()
    session.close()
    Base.metadata.drop_all(bind=test_engine)
    test_engine.dispose()


# ── Test 1: XML file upload ───────────────────────────────────────────────────
def test_1_upload_xml_success(client_and_db):
    """Uploading a valid XML file returns HTTP 201 and stores metadata."""
    client, db, tmp_path = client_and_db
    xml_content = b'<?xml version="1.0"?><orders><order id="1001"><amt>250.00</amt></order></orders>'
    files = {"file": ("orders.xml", io.BytesIO(xml_content), "application/xml")}

    response = client.post("/api/files/upload", files=files)
    assert response.status_code == 201
    data = response.json()
    assert data["success"] is True
    assert data["file"]["file_format"] == "XML"
    assert data["file"]["original_filename"] == "orders.xml"
    assert data["file"]["file_size"] == len(xml_content)
    assert data["file"]["upload_status"] == "STORED"

    # Verify physical file exists on disk
    stored_name = data["file"]["stored_filename"]
    assert (tmp_path / stored_name).exists()

    # Verify DB record
    db_file = db.execute(select(UploadedFile).where(UploadedFile.id == data["file"]["id"])).scalar_one()
    assert db_file.original_filename == "orders.xml"


# ── Test 2: CSV file upload ───────────────────────────────────────────────────
def test_2_upload_csv_success(client_and_db):
    """Uploading a valid CSV file returns HTTP 201 and sets format CSV."""
    client, db, tmp_path = client_and_db
    csv_content = b"order_id,sender,receiver,amount\n101,ACME,GLOBAL,999.50\n"
    files = {"file": ("transactions.csv", io.BytesIO(csv_content), "text/csv")}

    response = client.post("/api/v1/files/upload", files=files)
    assert response.status_code == 201
    data = response.json()
    assert data["success"] is True
    assert data["file"]["file_format"] == "CSV"
    assert data["file"]["original_filename"] == "transactions.csv"


# ── Test 3: JSON file upload ──────────────────────────────────────────────────
def test_3_upload_json_success(client_and_db):
    """Uploading a valid JSON file returns HTTP 201 and sets format JSON."""
    client, db, tmp_path = client_and_db
    json_content = b'{"transactions": [{"id": 1, "status": "APPROVED"}]}'
    files = {"file": ("data.json", io.BytesIO(json_content), "application/json")}

    response = client.post("/api/files/upload", files=files)
    assert response.status_code == 201
    data = response.json()
    assert data["success"] is True
    assert data["file"]["file_format"] == "JSON"


# ── Test 4: EDI file upload ───────────────────────────────────────────────────
def test_4_upload_edi_success(client_and_db):
    """Uploading a valid EDI X12 / EDIFACT file returns HTTP 201."""
    client, db, tmp_path = client_and_db
    edi_content = b"ISA*00*          *00*          *ZZ*SENDER1        *ZZ*RECEIVER1      *261130*1200*U*00401*000000001*0*T*:~GS*PO*SENDER1*RECEIVER1*20261130*1200*1*X*004010~"
    files = {"file": ("sample_850.edi", io.BytesIO(edi_content), "application/octet-stream")}

    response = client.post("/api/files/upload", files=files)
    assert response.status_code == 201
    data = response.json()
    assert data["success"] is True
    assert data["file"]["file_format"] == "EDI"


# ── Test 5: TXT file upload ───────────────────────────────────────────────────
def test_5_upload_txt_success(client_and_db):
    """Uploading a valid TXT file returns HTTP 201 and sets format TXT."""
    client, db, tmp_path = client_and_db
    txt_content = b"EDI 850 Transaction dump file content for troubleshooting."
    files = {"file": ("raw_edi_dump.txt", io.BytesIO(txt_content), "text/plain")}

    response = client.post("/api/files/upload", files=files)
    assert response.status_code == 201
    data = response.json()
    assert data["success"] is True
    assert data["file"]["file_format"] == "TXT"


# ── Test 6: Unsupported file extension ────────────────────────────────────────
def test_6_upload_unsupported_extension(client_and_db):
    """Uploading a file with unsupported extension returns HTTP 400."""
    client, db, tmp_path = client_and_db
    exe_content = b"MZ\x90\x00BinaryMockExecutable"
    files = {"file": ("malicious.exe", io.BytesIO(exe_content), "application/octet-stream")}

    response = client.post("/api/files/upload", files=files)
    assert response.status_code == 400
    data = response.json()
    assert data["success"] is False
    assert data["error"]["code"] == "BAD_REQUEST"
    assert "Unsupported file format" in data["error"]["message"]

    # No files written to disk
    assert len(list(tmp_path.iterdir())) == 0


# ── Test 7: Empty file rejection ──────────────────────────────────────────────
def test_7_upload_empty_file(client_and_db):
    """Uploading an empty (0 bytes) file returns HTTP 400."""
    client, db, tmp_path = client_and_db
    empty_content = b""
    files = {"file": ("empty.xml", io.BytesIO(empty_content), "application/xml")}

    response = client.post("/api/files/upload", files=files)
    assert response.status_code == 400
    data = response.json()
    assert data["success"] is False
    assert data["error"]["code"] == "BAD_REQUEST"
    assert "empty" in data["error"]["message"].lower()

    # No leftover file on disk
    assert len(list(tmp_path.iterdir())) == 0


# ── Test 8: Oversized file rejection ──────────────────────────────────────────
def test_8_upload_oversized_file(client_and_db, monkeypatch):
    """Uploading a file exceeding configured max size returns HTTP 413 and deletes partial file."""
    client, db, tmp_path = client_and_db
    # Set size limit to 0 MB (or 1 byte max)
    monkeypatch.setattr(settings, "MAX_UPLOAD_SIZE_MB", 0)

    content = b"<root><item>oversized</item></root>"
    files = {"file": ("large.xml", io.BytesIO(content), "application/xml")}

    response = client.post("/api/files/upload", files=files)
    assert response.status_code == 413
    data = response.json()
    assert data["success"] is False
    assert data["error"]["code"] == "FILE_TOO_LARGE"

    # Temporary file was removed
    assert len(list(tmp_path.iterdir())) == 0


# ── Test 9: Duplicate file detection & rejection ──────────────────────────────
def test_9_upload_duplicate_file_rejected(client_and_db):
    """Uploading an identical file twice returns HTTP 409 Conflict on second attempt."""
    client, db, tmp_path = client_and_db
    content = b"<invoice><number>INV-98765</number><total>1500.00</total></invoice>"
    files1 = {"file": ("invoice.xml", io.BytesIO(content), "application/xml")}

    # First upload succeeds
    resp1 = client.post("/api/files/upload", files=files1)
    assert resp1.status_code == 201

    # Second upload with same content (even with different filename)
    files2 = {"file": ("invoice_copy.xml", io.BytesIO(content), "application/xml")}
    resp2 = client.post("/api/files/upload", files=files2)
    assert resp2.status_code == 409
    data2 = resp2.json()
    assert data2["success"] is False
    assert data2["error"]["code"] == "CONFLICT"
    assert "Duplicate file detected" in data2["error"]["message"]

    # Verify only ONE file remains on disk
    assert len(list(tmp_path.iterdir())) == 1

    # Verify only ONE database record exists
    records = db.execute(select(UploadedFile)).scalars().all()
    assert len(records) == 1


# ── Test 10: Safe filename generation & path traversal prevention ─────────────
def test_10_safe_filename_generation(client_and_db):
    """Stored filename uses UUID; malicious path traversal in filename is neutralized."""
    client, db, tmp_path = client_and_db
    content = b"<order><id>456</id></order>"
    # Attempt directory traversal attack in filename
    malicious_filename = "../../../etc/passwd.xml"
    files = {"file": (malicious_filename, io.BytesIO(content), "application/xml")}

    response = client.post("/api/files/upload", files=files)
    assert response.status_code == 201
    data = response.json()

    stored_name = data["file"]["stored_filename"]
    # Stored name must be a UUID ending in .xml, never containing "passwd" or ".."
    assert "passwd" not in stored_name
    assert ".." not in stored_name
    assert stored_name.endswith(".xml")

    # Stored file must be located inside the configured upload directory
    stored_path = tmp_path / stored_name
    assert stored_path.exists()
    assert stored_path.is_file()

    # Original filename in DB should be sanitized to basename
    assert data["file"]["original_filename"] == "passwd.xml"


# ── Test 11: Accurate SHA-256 calculation ─────────────────────────────────────
def test_11_sha256_hash_calculation_correctness(client_and_db):
    """SHA-256 calculated during streaming matches exact hashlib calculation."""
    client, db, tmp_path = client_and_db
    content = b"order_num,part,qty\nORD-1234,PART-A,50\nORD-5678,PART-B,100\n"
    expected_hash = hashlib.sha256(content).hexdigest()

    files = {"file": ("sha_test.csv", io.BytesIO(content), "text/csv")}
    response = client.post("/api/files/upload", files=files)
    assert response.status_code == 201
    data = response.json()

    assert data["file"]["file_hash"] == expected_hash

    # Verify in DB
    db_file = db.execute(select(UploadedFile).where(UploadedFile.id == data["file"]["id"])).scalar_one()
    assert db_file.file_hash == expected_hash


# ── Test 12: GET uploaded files list ──────────────────────────────────────────
def test_12_get_uploaded_files_list(client_and_db):
    """GET /api/files and /api/v1/files list all uploaded files with pagination."""
    client, db, tmp_path = client_and_db
    # Upload two distinct files
    client.post(
        "/api/files/upload",
        files={"file": ("file1.xml", io.BytesIO(b"<doc1>test</doc1>"), "application/xml")},
    )
    client.post(
        "/api/files/upload",
        files={"file": ("file2.json", io.BytesIO(b'{"doc": 2}'), "application/json")},
    )

    # Test direct /api/files
    resp1 = client.get("/api/files")
    assert resp1.status_code == 200
    data1 = resp1.json()
    assert data1["total"] == 2
    assert len(data1["items"]) == 2

    # Test versioned /api/v1/files
    resp2 = client.get("/api/v1/files")
    assert resp2.status_code == 200
    data2 = resp2.json()
    assert data2["total"] == 2
    assert len(data2["items"]) == 2


# ── Test 13: GET file metadata by ID ──────────────────────────────────────────
def test_13_get_file_by_id_success(client_and_db):
    """GET /api/files/{id} returns file metadata without leaking internal storage paths."""
    client, db, tmp_path = client_and_db
    content = b"ISA*00*          *00*          *ZZ*S1             *ZZ*R1             *261130*1200*U*00401*000000002*0*T*:~"
    up_resp = client.post(
        "/api/files/upload",
        files={"file": ("edi_file.edi", io.BytesIO(content), "application/octet-stream")},
    )
    file_id = up_resp.json()["file"]["id"]

    resp = client.get(f"/api/files/{file_id}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["id"] == file_id
    assert data["original_filename"] == "edi_file.edi"
    assert data["file_format"] == "EDI"
    # Ensure internal disk path is NOT in the public response schema
    assert "storage_path" not in data


# ── Test 14: Nonexistent file ID returns 404 ──────────────────────────────────
def test_14_get_file_by_id_not_found(client_and_db):
    """Requesting an unknown file ID returns HTTP 404 with structured error JSON."""
    client, db, tmp_path = client_and_db
    response = client.get("/api/files/999999")
    assert response.status_code == 404
    data = response.json()
    assert data["success"] is False
    assert data["error"]["code"] == "NOT_FOUND"


# ── Test 15: Database persistence failure cleans up file from disk ────────────
def test_15_database_commit_failure_cleans_up_disk(client_and_db):
    """When database commit raises an exception, the written file is removed from disk."""
    client, db, tmp_path = client_and_db
    content = b"<test>cleanup_on_error</test>"
    files = {"file": ("error_test.xml", io.BytesIO(content), "application/xml")}

    with patch.object(db, "commit", side_effect=Exception("Simulated database failure")):
        response = client.post("/api/files/upload", files=files)
        assert response.status_code == 500
        data = response.json()
        assert data["success"] is False
        assert data["error"]["code"] == "DATABASE_ERROR"

    # Crucial assertion: the file was purged from disk!
    assert len(list(tmp_path.iterdir())) == 0
