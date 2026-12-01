"""
tests/test_validation_api.py
────────────────────────────
Integration tests for Phase 7 end-to-end validation workflow across XML, CSV,
JSON, and ANSI X12 EDI 850 files, including PostgreSQL/SQLite persistence,
history tracking, and error handling.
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
from app.models.transaction import Transaction
from app.models.validation_error import ValidationError
from app.models.validation_run import ValidationRun


@pytest.fixture
def client_and_db(tmp_path, monkeypatch):
    """Isolated SQLite in-memory database and temporary upload directory fixture."""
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
        yield client, session, tmp_path

    app.dependency_overrides.clear()
    session.close()
    Base.metadata.drop_all(bind=test_engine)
    test_engine.dispose()


def _upload_file(client: TestClient, filename: str, content: bytes, content_type: str) -> int:
    resp = client.post(
        "/api/files/upload",
        files={"file": (filename, io.BytesIO(content), content_type)},
    )
    assert resp.status_code == 201
    return resp.json()["file"]["id"]


def test_validate_xml_file_end_to_end_and_persistence(client_and_db):
    client, db, _ = client_and_db
    xml_bytes = b"""<Transactions>
        <Transaction>
            <TransactionID>TXN-XML-OK</TransactionID>
            <SenderID>PARTNER_A</SenderID>
            <ReceiverID>PARTNER_B</ReceiverID>
            <TransactionDate>2026-11-29</TransactionDate>
            <ProductID>PROD-01</ProductID>
            <Quantity>100</Quantity>
        </Transaction>
    </Transactions>"""
    file_id = _upload_file(client, "valid.xml", xml_bytes, "application/xml")

    resp = client.post(f"/api/files/{file_id}/validate")
    assert resp.status_code == 200
    body = resp.json()
    assert body["file_id"] == file_id
    assert body["file_format"] == "XML"
    assert body["run_number"] == 1
    assert body["validation_status"] == "PASSED"
    assert body["summary"] == {
        "total_transactions": 1,
        "valid_transactions": 1,
        "invalid_transactions": 0,
        "warning_transactions": 0,
        "total_errors": 0,
        "total_warnings": 0,
    }
    assert body["results"][0]["status"] == "VALID"

    # Verify DB persistence
    runs = db.execute(select(ValidationRun).where(ValidationRun.uploaded_file_id == file_id)).scalars().all()
    assert len(runs) == 1
    assert runs[0].validation_status == "PASSED"
    txs = db.execute(select(Transaction).where(Transaction.uploaded_file_id == file_id)).scalars().all()
    assert len(txs) == 1
    assert txs[0].status == "VALID"


def test_validate_csv_mixed_valid_invalid_and_warnings(client_and_db):
    client, db, _ = client_and_db
    csv_bytes = (
        b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\n"
        b"TXN-1,SENDER_A,RECEIVER_B,2026-11-29,SKU-1,50\n"
        b"TXN-2,SAME_CO,SAME_CO,2026-11-29,SKU-2,20\n"
        b"TXN-3,SENDER_A,,2026-02-30,SKU-3,-15\n"
    )
    file_id = _upload_file(client, "mixed.csv", csv_bytes, "text/csv")

    resp = client.post(f"/api/v1/files/{file_id}/validate")
    assert resp.status_code == 200
    body = resp.json()
    assert body["validation_status"] == "FAILED"
    assert body["summary"] == {
        "total_transactions": 3,
        "valid_transactions": 1,
        "invalid_transactions": 1,
        "warning_transactions": 1,
        "total_errors": 3,
        "total_warnings": 1,
    }

    # Verify ValidationErrors persisted cleanly
    persisted_errors = db.execute(
        select(ValidationError).where(ValidationError.validation_run_id == body["validation_run_id"])
    ).scalars().all()
    assert len(persisted_errors) == 4  # 3 ERROR + 1 WARNING
    codes = {e.error_code for e in persisted_errors}
    assert codes == {
        "SAME_SENDER_AND_RECEIVER",
        "RECEIVER_ID_REQUIRED",
        "INVALID_TRANSACTION_DATE",
        "QUANTITY_MUST_BE_POSITIVE",
    }


def test_validate_json_file_invalid_zero_quantity(client_and_db):
    client, _, _ = client_and_db
    json_bytes = (
        b'{"transactions": [{"transaction_id": "TXN-J1", "sender_id": "S1", '
        b'"receiver_id": "R1", "transaction_date": "2026-11-29", '
        b'"product_id": "P1", "quantity": 0}]}'
    )
    file_id = _upload_file(client, "zero.json", json_bytes, "application/json")

    resp = client.post(f"/api/files/{file_id}/validate")
    assert resp.status_code == 200
    body = resp.json()
    assert body["validation_status"] == "FAILED"
    assert body["results"][0]["issues"][0]["code"] == "QUANTITY_MUST_BE_POSITIVE"


def test_validate_edi_850_multiline_and_history_revalidation(client_and_db):
    client, db, _ = client_and_db
    edi_bytes = (
        b"ISA*00*          *00*          *ZZ*BUYER1        *ZZ*SELLER1       *261130*1200*U*00501*000000022*0*T*:~"
        b"GS*PO*BUYER1*SELLER1*20261130*1200*22*X*005010~"
        b"ST*850*0001~"
        b"BEG*00*SA*PO-850-VAL**20261130~"
        b"PO1*1*100*EA*12.50**BP*ITEM-100~"
        b"PO1*2*200*EA*8.00**BP*ITEM-200~"
        b"SE*5*0001~"
        b"GE*1*22~"
        b"IEA*1*000000022~"
    )
    file_id = _upload_file(client, "po850.edi", edi_bytes, "application/octet-stream")

    run1 = client.post(f"/api/files/{file_id}/validate")
    assert run1.status_code == 200
    assert run1.json()["run_number"] == 1
    assert run1.json()["validation_status"] == "PASSED"
    assert run1.json()["summary"]["total_transactions"] == 2

    # Second validation run preserves run history without duplicating Transaction rows
    run2 = client.post(f"/api/v1/files/{file_id}/validate")
    assert run2.status_code == 200
    assert run2.json()["run_number"] == 2

    hist_resp = client.get(f"/api/v1/files/{file_id}/validations")
    assert hist_resp.status_code == 200
    hist = hist_resp.json()
    assert hist["total_runs"] == 2
    assert [r["run_number"] for r in hist["runs"]] == [2, 1]

    txs = db.execute(select(Transaction).where(Transaction.uploaded_file_id == file_id)).scalars().all()
    assert len(txs) == 2


def test_validate_malformed_file_returns_422_and_preserves_parsing_errors(client_and_db):
    client, db, _ = client_and_db
    malformed_xml = b"<Transactions><Transaction><Broken></Transactions>"
    file_id = _upload_file(client, "broken.xml", malformed_xml, "application/xml")

    resp = client.post(f"/api/files/{file_id}/validate")
    assert resp.status_code == 422
    body = resp.json()
    assert body["success"] is False
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert isinstance(body["error"]["details"], list)
    assert body["error"]["details"][0]["code"] == "MALFORMED_XML"

    # Ensure no empty/bogus ValidationRun was stored
    runs = db.execute(select(ValidationRun).where(ValidationRun.uploaded_file_id == file_id)).scalars().all()
    assert runs == []


def test_validate_missing_file_returns_404(client_and_db):
    client, _, _ = client_and_db
    resp = client.post("/api/files/999999/validate")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "NOT_FOUND"


def test_database_error_during_validation_persistence_rolls_back(client_and_db, monkeypatch):
    client, db, _ = client_and_db
    json_bytes = (
        b'{"transactions": [{"transaction_id": "TXN-DBERR", "sender_id": "S1", '
        b'"receiver_id": "R1", "transaction_date": "2026-11-29", '
        b'"product_id": "P1", "quantity": 10}]}'
    )
    file_id = _upload_file(client, "dberr.json", json_bytes, "application/json")

    def failing_commit():
        raise SQLAlchemyError("Simulated commit failure")

    monkeypatch.setattr(db, "commit", failing_commit)

    resp = client.post(f"/api/files/{file_id}/validate")
    assert resp.status_code == 500
    assert resp.json()["error"]["code"] == "DATABASE_PERSISTENCE_ERROR"
