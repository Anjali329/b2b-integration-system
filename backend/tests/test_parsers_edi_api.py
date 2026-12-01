"""
tests/test_parsers_edi_api.py
─────────────────────────────
Integration tests for EDI parsing via FastAPI endpoints (Phase 6, Section 15.G).
"""
import io
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.database.session import Base, get_db
from app.main import app
from app.models.uploaded_file import UploadedFile
from app.parsers.registry import parser_registry


@pytest.fixture
def client_and_db(tmp_path, monkeypatch):
    """Isolated database and upload directory fixture."""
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


VALID_850_EDI = (
    b"ISA*00*          *00*          *ZZ*SENDER01      *ZZ*RECEIVER01    *261130*1200*U*00501*000000001*0*T*:~"
    b"GS*PO*SENDER01*RECEIVER01*20261130*1200*1*X*005010~"
    b"ST*850*0001~"
    b"BEG*00*SA*PO-API-101**20261130~"
    b"PO1*1*100*EA*10.00**BP*ITEM-A1~"
    b"SE*4*0001~"
    b"GE*1*1~"
    b"IEA*1*000000001~"
)


# ── Test 1..3: Upload EDI sample and parse via endpoint ───────────────────────
def test_upload_and_parse_valid_850_edi(client_and_db):
    client, db, tmp_path = client_and_db
    # 1. Upload EDI file
    up_resp = client.post("/api/files/upload", files={"file": ("order.edi", io.BytesIO(VALID_850_EDI), "application/octet-stream")})
    assert up_resp.status_code == 201
    file_id = up_resp.json()["file"]["id"]
    assert up_resp.json()["file"]["file_format"] == "EDI"

    # 2. Parse via direct endpoint
    parse_resp = client.post(f"/api/files/{file_id}/parse")
    assert parse_resp.status_code == 200
    data = parse_resp.json()
    assert data["status"] == "SUCCESS"
    assert data["file_format"] == "EDI"
    assert data["total_transactions"] == 1
    assert data["transactions"][0]["transaction_id"] == "PO-API-101"
    assert data["transactions"][0]["product_id"] == "ITEM-A1"
    assert data["transactions"][0]["quantity"] == 100

    # 3. Parse via versioned endpoint /api/v1/files/{id}/parse
    v1_resp = client.post(f"/api/v1/files/{file_id}/parse")
    assert v1_resp.status_code == 200
    assert v1_resp.json()["status"] == "SUCCESS"


# ── Test 4: Malformed EDI error response ──────────────────────────────────────
def test_parse_malformed_edi(client_and_db):
    client, db, tmp_path = client_and_db
    bad_edi = b"ISA*00*UNCLOSED_HEADER"
    up_resp = client.post("/api/files/upload", files={"file": ("bad.edi", io.BytesIO(bad_edi), "application/octet-stream")})
    file_id = up_resp.json()["file"]["id"]

    parse_resp = client.post(f"/api/files/{file_id}/parse")
    assert parse_resp.status_code == 200
    data = parse_resp.json()
    assert data["status"] == "FAILED"
    assert len(data["errors"]) >= 1


# ── Test 5: Unsupported EDI transaction type handling (e.g. 810) ──────────────
def test_unsupported_edi_transaction_type(client_and_db):
    client, db, tmp_path = client_and_db
    invoice_810 = (
        b"ISA*00*          *00*          *ZZ*S1             *ZZ*R1             *261130*1200*U*00501*000000001*0*T*:~"
        b"GS*IN*S1*R1*20261130*1200*1*X*005010~"
        b"ST*810*0001~"
        b"BIG*20261130*INV-1~"
        b"SE*3*0001~"
        b"GE*1*1~"
        b"IEA*1*000000001~"
    )
    up_resp = client.post("/api/files/upload", files={"file": ("inv.edi", io.BytesIO(invoice_810), "application/octet-stream")})
    file_id = up_resp.json()["file"]["id"]

    parse_resp = client.post(f"/api/files/{file_id}/parse")
    assert parse_resp.status_code == 200
    data = parse_resp.json()
    assert data["status"] == "FAILED"
    assert any(e["code"] == "UNSUPPORTED_TRANSACTION_TYPE" for e in data["errors"])


# ── Test 6: Arbitrary TXT files rejected as non-EDI ───────────────────────────
def test_arbitrary_txt_rejected(client_and_db):
    client, db, tmp_path = client_and_db
    txt_content = b"Regular log file or note text without ISA interchange header."
    up_resp = client.post("/api/files/upload", files={"file": ("log.txt", io.BytesIO(txt_content), "text/plain")})
    file_id = up_resp.json()["file"]["id"]

    parse_resp = client.post(f"/api/files/{file_id}/parse")
    assert parse_resp.status_code == 400
    assert parse_resp.json()["error"]["code"] == "BAD_REQUEST"


# ── Test 7: Supported EDI content inside TXT file is accepted ─────────────────
def test_edi_content_inside_txt_accepted(client_and_db):
    client, db, tmp_path = client_and_db
    up_resp = client.post("/api/files/upload", files={"file": ("order.txt", io.BytesIO(VALID_850_EDI), "text/plain")})
    file_id = up_resp.json()["file"]["id"]

    parse_resp = client.post(f"/api/files/{file_id}/parse")
    assert parse_resp.status_code == 200
    data = parse_resp.json()
    assert data["status"] == "SUCCESS"
    assert data["total_transactions"] == 1
    assert data["transactions"][0]["transaction_id"] == "PO-API-101"


# ── Test 8: EDI files are routed through ParserRegistry ───────────────────────
def test_edi_registered_in_parser_registry():
    assert parser_registry.is_supported("EDI")
    parser = parser_registry.get_parser("EDI")
    assert parser.__class__.__name__ == "EDIParser"


# ── Test 9: Missing file ID handling (404) ────────────────────────────────────
def test_missing_file_id(client_and_db):
    client, db, tmp_path = client_and_db
    parse_resp = client.post("/api/files/888888/parse")
    assert parse_resp.status_code == 404
    assert parse_resp.json()["error"]["code"] == "NOT_FOUND"


# ── Test 10: Original EDI file remains unchanged on disk ──────────────────────
def test_edi_file_unaltered_by_parsing(client_and_db):
    client, db, tmp_path = client_and_db
    up_resp = client.post("/api/files/upload", files={"file": ("unaltered.edi", io.BytesIO(VALID_850_EDI), "application/octet-stream")})
    file_id = up_resp.json()["file"]["id"]
    stored_name = up_resp.json()["file"]["stored_filename"]

    physical_path = tmp_path / stored_name
    before_bytes = physical_path.read_bytes()

    client.post(f"/api/files/{file_id}/parse")

    after_bytes = physical_path.read_bytes()
    assert before_bytes == after_bytes
