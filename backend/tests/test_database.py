"""
tests/test_database.py
──────────────────────
Comprehensive database architecture verification suite for Phase 3.

Verifies:
  1. Database connection succeeds.
  2. All 5 tables are created correctly.
  3. Uploaded file records can be inserted and retrieved.
  4. Transactions are correctly linked to uploaded files.
  5. Validation runs are linked to uploaded files.
  6. Validation errors are linked to validation runs.
  7. Foreign key relationships and cascade deletion work properly.
  8. Rollback works when a database operation fails.
  9. Multiple validation runs can exist for the same file without overwriting history.
 10. Duplicate transaction IDs can be stored for later duplicate detection.
"""
from datetime import datetime, timezone
from decimal import Decimal
import pytest
from sqlalchemy import create_engine, event, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.database.session import Base
from app.models import (
    UploadedFile,
    Transaction,
    ValidationRun,
    ValidationError,
    DuplicateRecord,
)


@pytest.fixture(scope="function")
def db_session():
    """
    Creates an isolated in-memory SQLite database for each test,
    with foreign key constraints explicitly enabled (SQLite disables FKs by default).
    """
    engine = create_engine("sqlite:///:memory:", echo=False)

    # Enable SQLite foreign key constraint enforcement
    @event.listens_for(engine, "connect")
    def set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    # Create all tables from SQLAlchemy models
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = TestingSession()

    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


# ── Test 1: Database connection succeeds ──────────────────────────────────────
def test_1_database_connection_succeeds(db_session):
    """Verifies that an active database connection executes queries successfully."""
    result = db_session.execute(text("SELECT 1")).scalar()
    assert result == 1


# ── Test 2: Tables are created correctly ──────────────────────────────────────
def test_2_tables_created_correctly(db_session):
    """Verifies that all 5 specified tables exist in the metadata schema."""
    expected_tables = {
        "uploaded_files",
        "transactions",
        "validation_runs",
        "validation_errors",
        "duplicate_records",
    }
    actual_tables = set(Base.metadata.tables.keys())
    assert expected_tables.issubset(actual_tables), (
        f"Missing tables: {expected_tables - actual_tables}"
    )


# ── Test 3: Uploaded file records can be inserted and retrieved ────────────────
def test_3_uploaded_file_insert_and_retrieve(db_session):
    """Verifies file metadata insertion and retrieval by ID and SHA-256 hash."""
    file_record = UploadedFile(
        original_filename="claims_batch_20261129.edi",
        stored_filename="claim_837_uuid_123.edi",
        file_hash="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        file_format="EDI",
        file_size=1048576,  # 1 MB
        storage_path="/uploads/2026/11/claim_837_uuid_123.edi",
        upload_status="STORED",
    )
    db_session.add(file_record)
    db_session.commit()

    retrieved = db_session.get(UploadedFile, file_record.id)
    assert retrieved is not None
    assert retrieved.original_filename == "claims_batch_20261129.edi"
    assert retrieved.file_format == "EDI"
    assert retrieved.file_size == 1048576
    assert retrieved.created_at is not None

    # Test query by hash
    stmt = select(UploadedFile).where(
        UploadedFile.file_hash == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    )
    found_by_hash = db_session.execute(stmt).scalar_one_or_none()
    assert found_by_hash is not None
    assert found_by_hash.id == file_record.id


# ── Test 4: Transactions are correctly linked to uploaded files ───────────────
def test_4_transactions_linked_to_uploaded_files(db_session):
    """Verifies transactions are linked to uploaded files via foreign keys and relationships."""
    file_record = UploadedFile(
        original_filename="orders_850.edi",
        stored_filename="orders_850_001.edi",
        file_hash="hash850",
        file_format="EDI",
        file_size=5120,
        storage_path="/uploads/orders_850_001.edi",
    )
    db_session.add(file_record)
    db_session.flush()

    tx1 = Transaction(
        uploaded_file_id=file_record.id,
        transaction_id="PO-10001",
        transaction_type="850",
        sender_id="PARTNER_A",
        receiver_id="ACME_CORP",
        quantity=Decimal("150.0000"),
        status="PENDING",
        raw_data={"segment": "BEG", "po_number": "PO-10001"},
    )
    tx2 = Transaction(
        uploaded_file_id=file_record.id,
        transaction_id="PO-10002",
        transaction_type="850",
        sender_id="PARTNER_A",
        receiver_id="ACME_CORP",
        quantity=Decimal("75.5000"),
        status="PENDING",
        raw_data={"segment": "BEG", "po_number": "PO-10002"},
    )
    db_session.add_all([tx1, tx2])
    db_session.commit()

    # Verify relationship from file side
    refreshed_file = db_session.get(UploadedFile, file_record.id)
    assert len(refreshed_file.transactions) == 2
    assert refreshed_file.transactions[0].transaction_id == "PO-10001"
    assert refreshed_file.transactions[0].raw_data["po_number"] == "PO-10001"

    # Verify relationship from transaction side
    assert tx1.uploaded_file.original_filename == "orders_850.edi"


# ── Test 5: Validation runs are linked to files ───────────────────────────────
def test_5_validation_runs_linked_to_files(db_session):
    """Verifies that validation runs link correctly to their parent file."""
    file_record = UploadedFile(
        original_filename="claims_837.xml",
        stored_filename="claims_837.xml",
        file_hash="hash837xml",
        file_format="XML",
        file_size=2048,
        storage_path="/uploads/claims_837.xml",
    )
    db_session.add(file_record)
    db_session.flush()

    run = ValidationRun(
        uploaded_file_id=file_record.id,
        run_number=1,
        validation_status="RUNNING",
        total_transactions=10,
        valid_transactions=8,
        invalid_transactions=2,
        warning_transactions=0,
        total_errors=2,
    )
    db_session.add(run)
    db_session.commit()

    refreshed_file = db_session.get(UploadedFile, file_record.id)
    assert len(refreshed_file.validation_runs) == 1
    assert refreshed_file.validation_runs[0].total_transactions == 10
    assert refreshed_file.validation_runs[0].invalid_transactions == 2


# ── Test 6: Validation errors are linked to validation runs ───────────────────
def test_6_validation_errors_linked_to_validation_runs(db_session):
    """Verifies validation errors are linked to their respective validation run."""
    file_record = UploadedFile(
        original_filename="test.edi",
        stored_filename="test_file.edi",
        file_hash="hash_test",
        file_format="EDI",
        file_size=1024,
        storage_path="/uploads/test.edi",
    )
    db_session.add(file_record)
    db_session.flush()

    run = ValidationRun(
        uploaded_file_id=file_record.id,
        run_number=1,
        validation_status="FAILED",
    )
    db_session.add(run)
    db_session.flush()

    err = ValidationError(
        validation_run_id=run.id,
        transaction_id="TX-837-555",
        error_code="ERR_MANDATORY_SEG_MISSING",
        error_category="SYNTAX",
        severity="ERROR",
        field_name="CLM05",
        actual_value=None,
        expected_value="Facility Code Value",
        source_location="Segment CLM, Line 22",
        description="Mandatory element CLM05 missing in claim submission",
        suggested_resolution="Supply valid 2-character POS code in element CLM05-1",
    )
    db_session.add(err)
    db_session.commit()

    refreshed_run = db_session.get(ValidationRun, run.id)
    assert len(refreshed_run.validation_errors) == 1
    assert refreshed_run.validation_errors[0].error_code == "ERR_MANDATORY_SEG_MISSING"
    assert refreshed_run.validation_errors[0].severity == "ERROR"
    assert refreshed_run.validation_errors[0].validation_run.id == run.id


# ── Test 7: Foreign key relationships and cascade deletion ────────────────────
def test_7_foreign_key_relationships_and_cascade(db_session):
    """Verifies that cascading deletion removes all child transactions and validation runs."""
    file_record = UploadedFile(
        original_filename="cascade_test.edi",
        stored_filename="cascade_test_stored.edi",
        file_hash="hash_cascade",
        file_format="EDI",
        file_size=4096,
        storage_path="/uploads/cascade.edi",
    )
    db_session.add(file_record)
    db_session.flush()

    tx = Transaction(
        uploaded_file_id=file_record.id,
        transaction_id="TX-CASC-1",
        transaction_type="850",
    )
    run = ValidationRun(
        uploaded_file_id=file_record.id,
        run_number=1,
    )
    db_session.add_all([tx, run])
    db_session.flush()

    err = ValidationError(
        validation_run_id=run.id,
        error_code="ERR_TEST",
        error_category="TEST",
        description="Cascade test error",
    )
    dup = DuplicateRecord(
        validation_run_id=run.id,
        original_transaction_id="TX-ORIG-1",
        duplicate_transaction_id="TX-DUP-1",
        duplicate_type="EXACT_HASH",
    )
    db_session.add_all([err, dup])
    db_session.commit()

    # Verify records exist before delete
    assert db_session.get(Transaction, tx.id) is not None
    assert db_session.get(ValidationRun, run.id) is not None
    assert db_session.get(ValidationError, err.id) is not None
    assert db_session.get(DuplicateRecord, dup.id) is not None

    # Delete parent UploadedFile
    db_session.delete(file_record)
    db_session.commit()

    # Verify cascading removal of child records
    assert db_session.get(Transaction, tx.id) is None
    assert db_session.get(ValidationRun, run.id) is None
    assert db_session.get(ValidationError, err.id) is None
    assert db_session.get(DuplicateRecord, dup.id) is None

    # Verify FK constraint violation raises IntegrityError on invalid parent ID
    with pytest.raises(IntegrityError):
        invalid_tx = Transaction(
            uploaded_file_id=99999,  # Non-existent file ID
            transaction_id="TX-INVALID",
            transaction_type="850",
        )
        db_session.add(invalid_tx)
        db_session.commit()
    db_session.rollback()


# ── Test 8: Rollback works when a database operation fails ────────────────────
def test_8_rollback_works_on_failure(db_session):
    """Verifies that uncommitted changes are discarded when session.rollback() is invoked."""
    file_record = UploadedFile(
        original_filename="rollback_test.edi",
        stored_filename="rollback_test.edi",
        file_hash="hash_rollback",
        file_format="EDI",
        file_size=1024,
        storage_path="/uploads/rb.edi",
    )
    db_session.add(file_record)
    db_session.commit()

    initial_count = db_session.execute(
        select(Transaction).where(Transaction.uploaded_file_id == file_record.id)
    ).scalars().all()
    assert len(initial_count) == 0

    try:
        tx_valid = Transaction(
            uploaded_file_id=file_record.id,
            transaction_id="TX-RB-1",
            transaction_type="850",
        )
        db_session.add(tx_valid)
        db_session.flush()

        # Simulate unexpected failure
        raise ValueError("Simulated unexpected failure during processing")
    except ValueError:
        db_session.rollback()

    # Confirm tx_valid was rolled back
    after_rollback = db_session.execute(
        select(Transaction).where(Transaction.uploaded_file_id == file_record.id)
    ).scalars().all()
    assert len(after_rollback) == 0


# ── Test 9: Multiple validation runs can exist for the same file ──────────────
def test_9_multiple_validation_runs_can_exist_for_same_file(db_session):
    """
    Verifies that re-running validation creates a new ValidationRun row without
    overwriting historical run records.
    """
    file_record = UploadedFile(
        original_filename="multi_run_audit.edi",
        stored_filename="multi_run_audit.edi",
        file_hash="hash_multi_run",
        file_format="EDI",
        file_size=2048,
        storage_path="/uploads/multi_run.edi",
    )
    db_session.add(file_record)
    db_session.flush()

    # Pass 1: Initial run with errors
    run1 = ValidationRun(
        uploaded_file_id=file_record.id,
        run_number=1,
        validation_status="FAILED",
        total_transactions=5,
        invalid_transactions=2,
        total_errors=2,
    )
    db_session.add(run1)
    db_session.flush()

    err1 = ValidationError(
        validation_run_id=run1.id,
        error_code="ERR_01",
        error_category="SYNTAX",
        description="First run error",
    )
    db_session.add(err1)
    db_session.commit()

    # Pass 2: Revalidation run after troubleshooting
    run2 = ValidationRun(
        uploaded_file_id=file_record.id,
        run_number=2,
        validation_status="PASSED",
        total_transactions=5,
        valid_transactions=5,
        invalid_transactions=0,
        total_errors=0,
    )
    db_session.add(run2)
    db_session.commit()

    # Verify both runs coexist under the file
    refreshed_file = db_session.get(UploadedFile, file_record.id)
    assert len(refreshed_file.validation_runs) == 2
    assert refreshed_file.validation_runs[0].run_number == 1
    assert refreshed_file.validation_runs[0].validation_status == "FAILED"
    assert refreshed_file.validation_runs[1].run_number == 2
    assert refreshed_file.validation_runs[1].validation_status == "PASSED"
    # Verify run 1 errors are preserved
    assert len(refreshed_file.validation_runs[0].validation_errors) == 1
    assert len(refreshed_file.validation_runs[1].validation_errors) == 0


# ── Test 10: Duplicate transaction IDs can be stored for duplicate detection ──
def test_10_duplicate_transaction_ids_can_be_stored(db_session):
    """
    Verifies that identical transaction_ids are permitted in the database
    so that duplicate detection logic can later flag them.
    """
    file_record = UploadedFile(
        original_filename="duplicate_test.edi",
        stored_filename="duplicate_test.edi",
        file_hash="hash_dup",
        file_format="EDI",
        file_size=4096,
        storage_path="/uploads/dup.edi",
    )
    db_session.add(file_record)
    db_session.flush()

    shared_tx_id = "INV-2026-9999"

    tx_first = Transaction(
        uploaded_file_id=file_record.id,
        transaction_id=shared_tx_id,
        transaction_type="810",
        sender_id="SUPPLIER_X",
        receiver_id="BUYER_Y",
        quantity=Decimal("10.0000"),
        status="PENDING",
    )
    tx_second = Transaction(
        uploaded_file_id=file_record.id,
        transaction_id=shared_tx_id,  # Identical transaction ID
        transaction_type="810",
        sender_id="SUPPLIER_X",
        receiver_id="BUYER_Y",
        quantity=Decimal("10.0000"),
        status="PENDING",
    )
    # Both must commit without unique constraint violations
    db_session.add_all([tx_first, tx_second])
    db_session.commit()

    matches = db_session.execute(
        select(Transaction).where(Transaction.transaction_id == shared_tx_id)
    ).scalars().all()
    assert len(matches) == 2
    assert matches[0].id != matches[1].id
    assert matches[0].transaction_id == matches[1].transaction_id
