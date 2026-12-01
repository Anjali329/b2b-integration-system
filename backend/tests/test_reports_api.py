"""
tests/test_reports_api.py
─────────────────────────
Tests for Phase 10 Validation Reports, Processing Summaries, and CSV/JSON Exports:
  • Validation Reports (tests 12..17: per-file, per-run, historical runs preserved,
    transaction counts vs issue counts, NOT_VALIDATED handling, no rerun)
  • Processing Summaries (system scope, file scope, honest status separation)
  • CSV & JSON Exports (exact filter parity + export limit enforcement & notification)
"""
import csv
import io
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.database.session import Base, get_db
from app.main import app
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


def _upload(client: TestClient, fname: str, content: bytes, ctype: str = "text/csv") -> int:
    up = client.post("/api/files/upload", files={"file": (fname, io.BytesIO(content), ctype)})
    assert up.status_code == 201
    return up.json()["file"]["id"]


def _upload_and_validate(client: TestClient, fname: str, content: bytes, ctype: str = "text/csv"):
    fid = _upload(client, fname, content, ctype)
    val = client.post(f"/api/v1/files/{fid}/validate")
    assert val.status_code == 200
    return fid, val.json()


# ── Validation Report Tests (12..17) ──────────────────────────────────────────
def test_validation_report_distinguishes_tx_vs_issue_counts_and_preserves_history(client_and_db):
    client, db = client_and_db
    # 2 transactions: T1 has 2 ERRORs + 1 WARNING; T2 is VALID
    csv_data = (
        b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\n"
        b"T1,SAME,SAME,2026-12-01,,-5\n"
        b"T2,BUYER_1,SELLER_1,2026-12-01,SKU-2,10\n"
    )
    fid, r1 = _upload_and_validate(client, "report_test.csv", csv_data)
    r2 = client.post(f"/api/v1/files/{fid}/validate").json()

    run_count_before = len(
        db.execute(select(ValidationRun).where(ValidationRun.uploaded_file_id == fid)).scalars().all()
    )
    assert run_count_before == 2

    # File-level validation report reflects latest run + preserves BOTH historical runs
    rep_file = client.get(f"/api/v1/reports/validation/files/{fid}")
    assert rep_file.status_code == 200
    body = rep_file.json()
    assert body["scope"] == "FILE"
    assert body["validation_run_id"] == r2["validation_run_id"]
    assert body["is_latest_run"] is True
    assert body["total_transactions"] == 2
    assert body["valid_transactions"] == 1
    assert body["invalid_transactions"] == 1
    assert body["warning_transactions"] == 0  # T1 is INVALID even though it also had a warning
    assert body["total_errors"] == 2
    assert body["total_warnings"] == 1
    assert body["total_validation_runs"] == 2
    assert [h["run_number"] for h in body["run_history"]] == [2, 1]

    # Run-level validation report can still inspect historical Run #1
    rep_run1 = client.get(f"/api/v1/reports/validation/runs/{r1['validation_run_id']}")
    assert rep_run1.status_code == 200
    assert rep_run1.json()["scope"] == "VALIDATION_RUN"
    assert rep_run1.json()["run_number"] == 1
    assert rep_run1.json()["is_latest_run"] is False

    # Generating reports MUST NOT rerun validation or create extra ValidationRun rows
    run_count_after = len(
        db.execute(select(ValidationRun).where(ValidationRun.uploaded_file_id == fid)).scalars().all()
    )
    assert run_count_after == 2


def test_validation_report_for_unvalidated_file_returns_not_validated(client_and_db):
    client, _ = client_and_db
    fid = _upload(
        client,
        "unval.csv",
        b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\nT1,S1,R1,2026-12-01,P1,10\n",
    )
    resp = client.get(f"/api/reports/validation/files/{fid}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["validation_status"] == "NOT_VALIDATED"
    assert body["total_validation_runs"] == 0
    assert body["total_transactions"] == 0
    assert client.get("/api/v1/reports/validation/files/999999").status_code == 404
    assert client.get("/api/v1/reports/validation/runs/999999").status_code == 404


# ── Processing Summary Report Tests ───────────────────────────────────────────
def test_processing_summary_system_and_file_scopes(client_and_db):
    client, _ = client_and_db
    fid_ok, _ = _upload_and_validate(
        client,
        "ok.csv",
        b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\nT1,B1,S1,2026-12-01,P1,10\n",
    )
    fid_dup, _ = _upload_and_validate(
        client,
        "dup.csv",
        b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\nT1,B1,S1,2026-12-01,P1,20\nT2,B1,S1,2026-12-01,P2,-5\n",
    )
    _upload(
        client,
        "pending.csv",
        b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\nT3,B1,S1,2026-12-01,P3,5\n",
    )

    sys_resp = client.get("/api/v1/reports/summary")
    assert sys_resp.status_code == 200
    sys_body = sys_resp.json()
    assert sys_body["scope"] == "SYSTEM"
    assert sys_body["total_files"] == 3
    assert sys_body["validated_files"] == 2
    assert sys_body["unvalidated_files"] == 1
    assert sys_body["file_validation_breakdown"] == {
        "NOT_VALIDATED": 1,
        "PASSED": 1,
        "FAILED": 1,
    }
    assert sys_body["total_transactions"] == 3
    assert sys_body["valid_transactions"] == 2
    assert sys_body["invalid_transactions"] == 1
    assert sys_body["duplicate_transactions"] == 1
    assert sys_body["cross_file_duplicates"] == 1
    assert sys_body["total_validation_errors"] == 1

    # Single-file scope
    file_sum = client.get(f"/api/v1/reports/summary?file_id={fid_dup}").json()
    assert file_sum["scope"] == "FILE"
    assert file_sum["total_files"] == 1
    assert file_sum["total_transactions"] == 2
    assert file_sum["duplicate_transactions"] == 1

    assert client.get("/api/v1/reports/summary?file_id=999999").status_code == 404


# ── CSV & JSON Export Tests (Filter Parity + Row Limit Enforcement) ───────────
def test_export_csv_and_json_match_filters_and_communicate_row_limit(client_and_db):
    client, _ = client_and_db
    csv_data = (
        b"TransactionID,SenderID,ReceiverID,TransactionDate,ProductID,Quantity\n"
        b"EX-1,BUYER_E,SELLER_E,2026-12-01,P1,10\n"
        b"EX-2,BUYER_E,SELLER_E,2026-12-01,P2,-10\n"
        b"EX-3,BUYER_E,SELLER_E,2026-12-01,P3,-20\n"
    )
    fid, _ = _upload_and_validate(client, "export_src.csv", csv_data)

    # 1. Filtered JSON export with max_rows=1 (2 INVALID rows match -> limit_reached=True)
    json_exp = client.get(
        f"/api/v1/reports/export?report_type=transactions&export_format=json"
        f"&file_id={fid}&validation_status=INVALID&max_rows=1"
    )
    assert json_exp.status_code == 200
    assert json_exp.headers["X-Export-Row-Count"] == "1"
    assert json_exp.headers["X-Export-Total-Matching"] == "2"
    assert json_exp.headers["X-Export-Limit"] == "1"
    assert json_exp.headers["X-Export-Truncated"] == "true"
    jbody = json_exp.json()
    assert jbody["limit_reached"] is True
    assert jbody["exported_count"] == 1
    assert jbody["total_matching"] == 2
    assert len(jbody["items"]) == 1
    assert jbody["items"][0]["validation_status"] == "INVALID"

    # 2. Filtered CSV export without truncation
    csv_exp = client.get(
        f"/api/reports/export?report_type=transactions&export_format=csv"
        f"&file_id={fid}&validation_status=INVALID"
    )
    assert csv_exp.status_code == 200
    assert csv_exp.headers["X-Export-Truncated"] == "false"
    assert csv_exp.headers["X-Export-Row-Count"] == "2"
    parsed_csv = list(csv.DictReader(io.StringIO(csv_exp.text)))
    assert len(parsed_csv) == 2
    assert all(row["validation_status"] == "INVALID" for row in parsed_csv)

    # 3. Export files & duplicates datasets too
    files_csv = client.get(f"/api/v1/reports/export?report_type=files&export_format=csv&file_id={fid}")
    assert files_csv.status_code == 200
    assert len(list(csv.DictReader(io.StringIO(files_csv.text)))) == 1
