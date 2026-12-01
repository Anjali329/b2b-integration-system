"""
app/services/duplicate_service.py
─────────────────────────────────
Service layer for Phase 8 Duplicate Transaction Detection, indexed PostgreSQL
cross-file lookups, concurrency locking, idempotent persistence, and retrieval.
"""
import hashlib
from typing import Dict, List, Optional, Sequence, Set, Tuple

from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import NotFoundError
from app.core.logging_config import get_logger
from app.models.duplicate_record import DuplicateRecord
from app.models.transaction import Transaction
from app.models.uploaded_file import UploadedFile
from app.models.validation_run import ValidationRun
from app.schemas.duplicate import (
    CrossFileDuplicatesResponse,
    DuplicateDetectionSummary,
    DuplicateRecordItem,
    FileDuplicateReportResponse,
)
from app.schemas.transaction import CommonTransaction
from app.validators.duplicate_detector import (
    DetectedDuplicateMatch,
    DuplicateDetector,
    ExistingTransactionRef,
    TransactionIdentityKey,
    build_transaction_identity,
    duplicate_detector,
    normalize_identifier,
)

logger = get_logger("app.services.duplicate_service")


def _advisory_lock_key(identity_key: TransactionIdentityKey) -> int:
    """
    Derives a deterministic signed 64-bit PostgreSQL advisory lock key
    for the complete composite partner-scoped identity:
      (normalized_sender_id, normalized_receiver_id, normalized_transaction_id).
    """
    norm_sender, norm_receiver, norm_tx_id = identity_key
    composite_str = f"{norm_sender}\x1f{norm_receiver}\x1f{norm_tx_id}"
    digest = hashlib.blake2b(composite_str.encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(digest, byteorder="big", signed=True)


class DuplicateService:
    """Orchestrates duplicate detection, persistence, and retrieval workflows."""

    def __init__(self, detector: Optional[DuplicateDetector] = None) -> None:
        self._detector = detector or duplicate_detector

    def _acquire_pg_advisory_locks(
        self,
        db: Session,
        identity_keys: Sequence[TransactionIdentityKey],
    ) -> None:
        """
        Acquires transaction-scoped PostgreSQL advisory locks in sorted order
        for the complete composite identities to serialize concurrent uploads
        without blocking unrelated trading partners using the same transaction_id.
        """
        if not identity_keys:
            return
        bind = db.get_bind()
        if bind is None or bind.dialect.name != "postgresql":
            return

        lock_ids = sorted({_advisory_lock_key(key) for key in identity_keys})
        for lock_id in lock_ids:
            db.execute(text("SELECT pg_advisory_xact_lock(:lock_id)"), {"lock_id": lock_id})

    def fetch_cross_file_originals(
        self,
        db: Session,
        current_file_id: int,
        transactions: Sequence[CommonTransaction],
    ) -> Dict[TransactionIdentityKey, ExistingTransactionRef]:
        """
        Queries PostgreSQL for pre-existing Transaction rows from OTHER files
        matching any composite partner-scoped identity in the current file.
        Uses indexed normalized_transaction_id IN (...) to narrow candidates,
        then strictly compares (sender_id, receiver_id, transaction_id).
        """
        candidate_keys: Set[TransactionIdentityKey] = set()
        for tx in transactions:
            key = build_transaction_identity(tx.transaction_id, tx.sender_id, tx.receiver_id)
            if key is not None:
                candidate_keys.add(key)

        if not candidate_keys:
            return {}

        norm_tx_ids = sorted({k[2] for k in candidate_keys})

        # Serialize concurrent checks/inserts per composite identity on PostgreSQL
        self._acquire_pg_advisory_locks(db, sorted(candidate_keys))

        stmt = (
            select(
                Transaction.id,
                Transaction.uploaded_file_id,
                Transaction.transaction_id,
                Transaction.sender_id,
                Transaction.receiver_id,
            )
            .where(
                Transaction.uploaded_file_id != current_file_id,
                Transaction.normalized_transaction_id.in_(norm_tx_ids),
            )
            .order_by(Transaction.id.asc())
        )

        cross_map: Dict[TransactionIdentityKey, ExistingTransactionRef] = {}
        for row in db.execute(stmt).all():
            row_key = build_transaction_identity(row.transaction_id, row.sender_id, row.receiver_id)
            if row_key is None or row_key not in candidate_keys:
                continue
            # Keep only the earliest occurrence (lowest Transaction.id) as original
            if row_key not in cross_map:
                cross_map[row_key] = ExistingTransactionRef(
                    record_id=row.id,
                    file_id=row.uploaded_file_id,
                    transaction_id=row.transaction_id,
                    sender_id=row.sender_id,
                    receiver_id=row.receiver_id,
                )

        return cross_map

    def detect_and_persist_for_run(
        self,
        db: Session,
        *,
        file_id: int,
        validation_run_id: int,
        transactions: Sequence[CommonTransaction],
        persisted_transactions: Sequence[Transaction],
    ) -> Tuple[DuplicateDetectionSummary, List[DuplicateRecordItem]]:
        """
        Detects within-file and cross-file duplicates for an active ValidationRun
        and persists DuplicateRecord rows idempotently (no redundant rows on re-validation).

        Must be called AFTER persisted_transactions have been flushed so primary keys exist.
        """
        cross_map = self.fetch_cross_file_originals(
            db=db,
            current_file_id=file_id,
            transactions=transactions,
        )

        matches, summary = self._detector.detect(
            transactions=transactions,
            current_file_id=file_id,
            existing_cross_file_map=cross_map,
        )

        # Load existing duplicate signatures for this duplicate_file_id to ensure
        # re-validation never inserts redundant DuplicateRecord rows while never
        # suppressing legitimate duplicates from distinct partner combinations.
        existing_rows = list(
            db.execute(
                select(DuplicateRecord)
                .where(DuplicateRecord.duplicate_file_id == file_id)
                .options(selectinload(DuplicateRecord.duplicate_transaction))
            )
            .scalars()
            .all()
        )
        existing_by_sig: Dict[
            Tuple[str, Optional[TransactionIdentityKey], Optional[int], Optional[int], Optional[int]],
            DuplicateRecord,
        ] = {}
        for rec in existing_rows:
            dup_tx = rec.duplicate_transaction
            rec_identity = (
                build_transaction_identity(
                    dup_tx.transaction_id,
                    dup_tx.sender_id,
                    dup_tx.receiver_id,
                )
                if dup_tx is not None
                else None
            )
            sig_existing = (
                rec.duplicate_type,
                rec_identity,
                rec.duplicate_transaction_record_id,
                rec.original_transaction_record_id,
                rec.original_file_id,
            )
            existing_by_sig[sig_existing] = rec

        items: List[DuplicateRecordItem] = []
        for match in matches:
            dup_tx_obj = (
                persisted_transactions[match.current_index]
                if match.current_index < len(persisted_transactions)
                else None
            )
            dup_tx_record_id = dup_tx_obj.id if dup_tx_obj is not None else None
            match_identity = (
                build_transaction_identity(
                    dup_tx_obj.transaction_id,
                    dup_tx_obj.sender_id,
                    dup_tx_obj.receiver_id,
                )
                if dup_tx_obj is not None
                else None
            )
            orig_tx_record_id = match.original_transaction_record_id
            if match.duplicate_type == "WITHIN_FILE" and match.original_index is not None:
                if match.original_index < len(persisted_transactions):
                    orig_tx_record_id = persisted_transactions[match.original_index].id

            sig = (
                match.duplicate_type,
                match_identity,
                dup_tx_record_id,
                orig_tx_record_id,
                match.original_file_id,
            )

            existing_rec = existing_by_sig.get(sig)
            if existing_rec is not None:
                items.append(DuplicateRecordItem.model_validate(existing_rec))
                continue

            db_rec = DuplicateRecord(
                validation_run_id=validation_run_id,
                original_transaction_id=match.original_transaction_id[:100],
                duplicate_transaction_id=match.duplicate_transaction_id[:100],
                duplicate_type=match.duplicate_type[:50],
                original_transaction_record_id=orig_tx_record_id,
                duplicate_transaction_record_id=dup_tx_record_id,
                original_file_id=match.original_file_id,
                duplicate_file_id=file_id,
                original_source_location=(
                    match.original_source_location[:100]
                    if match.original_source_location
                    else None
                ),
                source_location=match.source_location[:100] if match.source_location else None,
                details=match.details,
            )
            db.add(db_rec)
            db.flush()
            existing_by_sig[sig] = db_rec
            items.append(DuplicateRecordItem.model_validate(db_rec))

        logger.info(
            f"Duplicate detection for file ID {file_id} (run_id={validation_run_id}): "
            f"examined={summary.total_transactions_examined}, unique={summary.unique_transactions}, "
            f"duplicates={summary.duplicate_transactions} "
            f"(within={summary.within_file_duplicates}, cross={summary.cross_file_duplicates})"
        )
        return summary, items

    def get_file_duplicates(
        self,
        db: Session,
        file_id: int,
    ) -> FileDuplicateReportResponse:
        """Retrieves duplicate detection summary and records associated with file_id."""
        uploaded_file = db.get(UploadedFile, file_id)
        if not uploaded_file:
            raise NotFoundError(f"Uploaded file with ID {file_id} not found.")

        # Determine examined count from latest validation run or stored transactions
        latest_run = db.execute(
            select(ValidationRun)
            .where(ValidationRun.uploaded_file_id == file_id)
            .order_by(ValidationRun.run_number.desc())
            .limit(1)
        ).scalar_one_or_none()

        if latest_run is not None:
            total_examined = latest_run.total_transactions
        else:
            total_examined = int(
                db.execute(
                    select(func.count(Transaction.id)).where(Transaction.uploaded_file_id == file_id)
                ).scalar_one()
            )

        records = list(
            db.execute(
                select(DuplicateRecord)
                .where(
                    or_(
                        DuplicateRecord.duplicate_file_id == file_id,
                        DuplicateRecord.original_file_id == file_id,
                    )
                )
                .order_by(DuplicateRecord.id.asc())
            )
            .scalars()
            .all()
        )

        # Summary metrics reflect occurrences detected IN this file (duplicate_file_id == file_id)
        dup_in_file = [r for r in records if r.duplicate_file_id == file_id]
        within_count = sum(1 for r in dup_in_file if r.duplicate_type == "WITHIN_FILE")
        cross_count = sum(1 for r in dup_in_file if r.duplicate_type == "CROSS_FILE")
        total_dups = len(dup_in_file)
        unique_count = max(total_examined - total_dups, 0)

        summary = DuplicateDetectionSummary(
            total_transactions_examined=total_examined,
            unique_transactions=unique_count,
            duplicate_transactions=total_dups,
            within_file_duplicates=within_count,
            cross_file_duplicates=cross_count,
            skipped_missing_id=0,
        )

        return FileDuplicateReportResponse(
            file_id=file_id,
            summary=summary,
            duplicates=[DuplicateRecordItem.model_validate(r) for r in records],
        )

    def list_cross_file_duplicates(
        self,
        db: Session,
        *,
        duplicate_type: Optional[str] = None,
        transaction_id: Optional[str] = None,
        skip: int = 0,
        limit: int = 50,
    ) -> CrossFileDuplicatesResponse:
        """Lists persisted duplicate records across files with optional filtering."""
        filters = []
        if duplicate_type:
            filters.append(DuplicateRecord.duplicate_type == duplicate_type.strip().upper())
        if transaction_id:
            norm = normalize_identifier(transaction_id)
            filters.append(
                or_(
                    func.upper(func.trim(DuplicateRecord.duplicate_transaction_id)) == norm,
                    func.upper(func.trim(DuplicateRecord.original_transaction_id)) == norm,
                )
            )

        count_stmt = select(func.count(DuplicateRecord.id))
        list_stmt = select(DuplicateRecord).order_by(DuplicateRecord.id.desc())
        if filters:
            count_stmt = count_stmt.where(*filters)
            list_stmt = list_stmt.where(*filters)

        total = int(db.execute(count_stmt).scalar_one())
        rows = list(db.execute(list_stmt.offset(skip).limit(limit)).scalars().all())
        return CrossFileDuplicatesResponse(
            total=total,
            items=[DuplicateRecordItem.model_validate(r) for r in rows],
        )


# Shared singleton instance
duplicate_service = DuplicateService()
