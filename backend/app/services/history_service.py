"""
app/services/history_service.py
───────────────────────────────
Read-only service providing historical file processing, transaction history,
and duplicate transaction history with filtering, sorting, and pagination.

Design guarantees:
  • Read-only: Never mutates files, transactions, runs, errors, or duplicates.
  • Join-safe: Avoids Cartesian SQL joins across child tables so counts never inflate.
  • Partner-scoped: Preserves distinct (sender_id, receiver_id, transaction_id) rows
    and correlates ValidationErrors per run + row context.
"""
from typing import Any, Dict, List, Literal, Optional, Sequence, Set, Tuple

from sqlalchemy import Select, exists, func, or_, select
from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestError, NotFoundError
from app.models.duplicate_record import DuplicateRecord
from app.models.transaction import Transaction
from app.models.uploaded_file import UploadedFile
from app.models.validation_error import ValidationError
from app.models.validation_run import ValidationRun
from app.reports.aggregations import (
    build_pagination_meta,
    error_matches_transaction_row,
    fetch_latest_runs_by_file_ids,
    parse_utc_date_range,
)
from app.schemas.duplicate import DuplicateRecordItem
from app.schemas.reports import (
    DuplicateHistoryItem,
    DuplicateHistoryResponse,
    FileHistoryItem,
    FileHistoryResponse,
    TransactionHistoryDetailResponse,
    TransactionHistoryItem,
    TransactionHistoryResponse,
)
from app.schemas.validation import PersistedValidationErrorSchema
from app.validators.duplicate_detector import normalize_identifier

FileSortField = Literal["created_at", "original_filename", "file_size", "id"]
TxSortField = Literal["created_at", "transaction_date", "transaction_id", "id"]
DupSortField = Literal["detected_at", "id"]
SortOrder = Literal["asc", "desc"]
TxDateFilterField = Literal["created_at", "transaction_date"]


class HistoryService:
    """Provides filtered, sorted, paginated read-only historical queries."""

    # ── 1. File Processing History ────────────────────────────────────────────
    def _build_file_history_stmt(
        self,
        *,
        file_id: Optional[int] = None,
        filename: Optional[str] = None,
        file_format: Optional[str] = None,
        validation_status: Optional[str] = None,
        has_duplicates: Optional[bool] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        sort_by: FileSortField = "created_at",
        sort_order: SortOrder = "desc",
    ) -> Select:
        start_utc, end_utc = parse_utc_date_range(start_date, end_date)
        stmt = select(UploadedFile)

        if file_id is not None:
            stmt = stmt.where(UploadedFile.id == file_id)
        if filename and filename.strip():
            stmt = stmt.where(UploadedFile.original_filename.ilike(f"%{filename.strip()}%"))
        if file_format and file_format.strip():
            stmt = stmt.where(
                func.upper(UploadedFile.file_format) == file_format.strip().upper()
            )
        if start_utc is not None:
            stmt = stmt.where(UploadedFile.created_at >= start_utc)
        if end_utc is not None:
            stmt = stmt.where(UploadedFile.created_at <= end_utc)

        if validation_status and validation_status.strip():
            v_norm = validation_status.strip().upper()
            if v_norm == "NOT_VALIDATED":
                stmt = stmt.where(~UploadedFile.validation_runs.any())
            elif v_norm in {"PASSED", "FAILED", "WARNINGS", "RUNNING"}:
                latest_status_sq = (
                    select(ValidationRun.validation_status)
                    .where(ValidationRun.uploaded_file_id == UploadedFile.id)
                    .order_by(ValidationRun.run_number.desc())
                    .limit(1)
                    .scalar_subquery()
                )
                stmt = stmt.where(latest_status_sq == v_norm)
            else:
                raise BadRequestError(
                    f"Unsupported validation_status filter '{validation_status}'. "
                    "Allowed: PASSED, FAILED, WARNINGS, NOT_VALIDATED."
                )

        if has_duplicates is not None:
            dup_exists = exists(
                select(DuplicateRecord.id).where(
                    or_(
                        DuplicateRecord.duplicate_file_id == UploadedFile.id,
                        DuplicateRecord.original_file_id == UploadedFile.id,
                    )
                )
            )
            stmt = stmt.where(dup_exists if has_duplicates else ~dup_exists)

        sort_col_map = {
            "created_at": UploadedFile.created_at,
            "original_filename": UploadedFile.original_filename,
            "file_size": UploadedFile.file_size,
            "id": UploadedFile.id,
        }
        sort_col = sort_col_map[sort_by]
        order_expr = sort_col.asc() if sort_order == "asc" else sort_col.desc()
        return stmt.order_by(order_expr, UploadedFile.id.desc())

    def _hydrate_file_history_items(
        self,
        db: Session,
        files: Sequence[UploadedFile],
    ) -> List[FileHistoryItem]:
        if not files:
            return []

        file_ids = [f.id for f in files]

        # Extracted transaction counts (independent grouped query)
        tx_count_rows = db.execute(
            select(Transaction.uploaded_file_id, func.count(Transaction.id))
            .where(Transaction.uploaded_file_id.in_(file_ids))
            .group_by(Transaction.uploaded_file_id)
        ).all()
        tx_counts: Dict[int, int] = {fid: int(cnt) for fid, cnt in tx_count_rows}

        # Latest run + total historical run counts per file
        latest_runs, run_counts = fetch_latest_runs_by_file_ids(db, file_ids)

        # Distinct duplicate records referencing each file (either original or duplicate side)
        dup_rows = list(
            db.execute(
                select(DuplicateRecord).where(
                    or_(
                        DuplicateRecord.duplicate_file_id.in_(file_ids),
                        DuplicateRecord.original_file_id.in_(file_ids),
                    )
                )
            )
            .scalars()
            .all()
        )
        dup_ids_by_file: Dict[int, Set[int]] = {fid: set() for fid in file_ids}
        for rec in dup_rows:
            if rec.duplicate_file_id in dup_ids_by_file:
                dup_ids_by_file[rec.duplicate_file_id].add(rec.id)
            if rec.original_file_id in dup_ids_by_file:
                dup_ids_by_file[rec.original_file_id].add(rec.id)

        items: List[FileHistoryItem] = []
        for f in files:
            latest_run = latest_runs.get(f.id)
            run_total = run_counts.get(f.id, 0)
            dup_cnt = len(dup_ids_by_file.get(f.id, set()))

            if latest_run is None:
                latest_val_status = "NOT_VALIDATED"
                dup_status = "NOT_EVALUATED" if dup_cnt == 0 else "DUPLICATES_FOUND"
            else:
                latest_val_status = latest_run.validation_status
                dup_status = "DUPLICATES_FOUND" if dup_cnt > 0 else "NO_DUPLICATES"

            items.append(
                FileHistoryItem(
                    file_id=f.id,
                    original_filename=f.original_filename,
                    stored_filename=f.stored_filename,
                    file_format=f.file_format,
                    file_size=f.file_size,
                    file_hash=f.file_hash,
                    uploaded_at=f.created_at,
                    upload_status=f.upload_status,
                    parsing_status="NOT_TRACKED",
                    latest_validation_status=latest_val_status,
                    duplicate_status=dup_status,
                    extracted_transaction_count=tx_counts.get(f.id, 0),
                    validation_run_count=run_total,
                    latest_validation_run_id=latest_run.id if latest_run else None,
                    latest_run_number=latest_run.run_number if latest_run else None,
                    latest_validated_at=(
                        (latest_run.completed_at or latest_run.started_at) if latest_run else None
                    ),
                    valid_transaction_count=latest_run.valid_transactions if latest_run else 0,
                    invalid_transaction_count=latest_run.invalid_transactions if latest_run else 0,
                    warning_transaction_count=latest_run.warning_transactions if latest_run else 0,
                    total_validation_errors=latest_run.total_errors if latest_run else 0,
                    duplicate_count=dup_cnt,
                )
            )
        return items

    def get_file_history(
        self,
        db: Session,
        *,
        file_id: Optional[int] = None,
        filename: Optional[str] = None,
        file_format: Optional[str] = None,
        validation_status: Optional[str] = None,
        has_duplicates: Optional[bool] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        sort_by: FileSortField = "created_at",
        sort_order: SortOrder = "desc",
        page: int = 1,
        page_size: int = 20,
    ) -> FileHistoryResponse:
        base_stmt = self._build_file_history_stmt(
            file_id=file_id,
            filename=filename,
            file_format=file_format,
            validation_status=validation_status,
            has_duplicates=has_duplicates,
            start_date=start_date,
            end_date=end_date,
            sort_by=sort_by,
            sort_order=sort_order,
        )
        total = int(db.execute(select(func.count()).select_from(base_stmt.subquery())).scalar_one())
        offset = (page - 1) * page_size
        page_files = list(db.execute(base_stmt.offset(offset).limit(page_size)).scalars().all())
        items = self._hydrate_file_history_items(db, page_files)
        return FileHistoryResponse(
            pagination=build_pagination_meta(total=total, page=page, page_size=page_size),
            items=items,
        )

    # ── 2. Transaction History ────────────────────────────────────────────────
    def _build_transaction_history_stmt(
        self,
        *,
        file_id: Optional[int] = None,
        filename: Optional[str] = None,
        transaction_id: Optional[str] = None,
        transaction_record_id: Optional[int] = None,
        sender_id: Optional[str] = None,
        receiver_id: Optional[str] = None,
        transaction_type: Optional[str] = None,
        file_format: Optional[str] = None,
        validation_status: Optional[str] = None,
        error_code: Optional[str] = None,
        duplicate_type: Optional[str] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        date_field: TxDateFilterField = "created_at",
        sort_by: TxSortField = "created_at",
        sort_order: SortOrder = "desc",
    ) -> Select:
        start_utc, end_utc = parse_utc_date_range(start_date, end_date)
        stmt = select(Transaction, UploadedFile).join(
            UploadedFile, Transaction.uploaded_file_id == UploadedFile.id
        )

        if file_id is not None:
            stmt = stmt.where(Transaction.uploaded_file_id == file_id)
        if filename and filename.strip():
            stmt = stmt.where(UploadedFile.original_filename.ilike(f"%{filename.strip()}%"))
        if file_format and file_format.strip():
            stmt = stmt.where(
                func.upper(UploadedFile.file_format) == file_format.strip().upper()
            )
        if transaction_record_id is not None:
            stmt = stmt.where(Transaction.id == transaction_record_id)
        if transaction_id and transaction_id.strip():
            norm_tx = normalize_identifier(transaction_id)
            stmt = stmt.where(
                or_(
                    Transaction.normalized_transaction_id == norm_tx,
                    func.upper(func.trim(Transaction.transaction_id)) == norm_tx,
                )
            )
        if sender_id and sender_id.strip():
            stmt = stmt.where(
                func.upper(func.trim(Transaction.sender_id)) == sender_id.strip().upper()
            )
        if receiver_id and receiver_id.strip():
            stmt = stmt.where(
                func.upper(func.trim(Transaction.receiver_id)) == receiver_id.strip().upper()
            )
        if transaction_type and transaction_type.strip():
            stmt = stmt.where(
                func.upper(func.trim(Transaction.transaction_type)) == transaction_type.strip().upper()
            )
        if validation_status and validation_status.strip():
            v_norm = validation_status.strip().upper()
            if v_norm not in {"VALID", "INVALID", "WARNING", "PENDING"}:
                raise BadRequestError(
                    f"Unsupported transaction validation_status '{validation_status}'. "
                    "Allowed: VALID, INVALID, WARNING, PENDING."
                )
            stmt = stmt.where(func.upper(Transaction.status) == v_norm)

        if error_code and error_code.strip():
            err_norm = error_code.strip().upper()
            latest_run_id_sq = (
                select(ValidationRun.id)
                .where(ValidationRun.uploaded_file_id == Transaction.uploaded_file_id)
                .order_by(ValidationRun.run_number.desc())
                .limit(1)
                .scalar_subquery()
            )
            stmt = stmt.where(
                Transaction.status != "VALID",
                exists(
                    select(ValidationError.id).where(
                        ValidationError.validation_run_id == latest_run_id_sq,
                        ValidationError.transaction_id == Transaction.transaction_id,
                        func.upper(ValidationError.error_code) == err_norm,
                    )
                ),
            )

        if duplicate_type and duplicate_type.strip():
            d_norm = duplicate_type.strip().upper()
            if d_norm not in {"WITHIN_FILE", "CROSS_FILE"}:
                raise BadRequestError(
                    f"Unsupported duplicate_type '{duplicate_type}'. Allowed: WITHIN_FILE, CROSS_FILE."
                )
            stmt = stmt.where(
                exists(
                    select(DuplicateRecord.id).where(
                        or_(
                            DuplicateRecord.duplicate_transaction_record_id == Transaction.id,
                            DuplicateRecord.original_transaction_record_id == Transaction.id,
                        ),
                        func.upper(DuplicateRecord.duplicate_type) == d_norm,
                    )
                )
            )

        target_dt_col = (
            Transaction.transaction_date
            if date_field == "transaction_date"
            else Transaction.created_at
        )
        if start_utc is not None:
            stmt = stmt.where(target_dt_col >= start_utc)
        if end_utc is not None:
            stmt = stmt.where(target_dt_col <= end_utc)

        sort_col_map = {
            "created_at": Transaction.created_at,
            "transaction_date": Transaction.transaction_date,
            "transaction_id": Transaction.transaction_id,
            "id": Transaction.id,
        }
        sort_col = sort_col_map[sort_by]
        order_expr = sort_col.asc() if sort_order == "asc" else sort_col.desc()
        return stmt.order_by(order_expr, Transaction.id.desc())

    def _hydrate_transaction_items(
        self,
        db: Session,
        pairs: Sequence[Tuple[Transaction, UploadedFile]],
    ) -> Tuple[
        List[TransactionHistoryItem],
        Dict[int, List[ValidationError]],
        Dict[int, List[DuplicateRecord]],
        Dict[int, ValidationRun],
    ]:
        if not pairs:
            return [], {}, {}, {}

        txs = [tx for tx, _ in pairs]
        tx_ids = [tx.id for tx in txs]
        file_ids = list({tx.uploaded_file_id for tx in txs})
        biz_tx_ids = list({tx.transaction_id for tx in txs})

        latest_runs, _ = fetch_latest_runs_by_file_ids(db, file_ids)
        run_ids = [r.id for r in latest_runs.values()]

        # Batch-load ValidationErrors strictly scoped to latest ValidationRun of each file
        errors_by_run: Dict[int, List[ValidationError]] = {}
        if run_ids and biz_tx_ids:
            err_rows = list(
                db.execute(
                    select(ValidationError)
                    .where(
                        ValidationError.validation_run_id.in_(run_ids),
                        ValidationError.transaction_id.in_(biz_tx_ids),
                    )
                    .order_by(ValidationError.id.asc())
                )
                .scalars()
                .all()
            )
            for err in err_rows:
                errors_by_run.setdefault(err.validation_run_id, []).append(err)

        # Batch-load DuplicateRecords referencing these exact Transaction row PKs
        dup_rows = list(
            db.execute(
                select(DuplicateRecord)
                .where(
                    or_(
                        DuplicateRecord.duplicate_transaction_record_id.in_(tx_ids),
                        DuplicateRecord.original_transaction_record_id.in_(tx_ids),
                    )
                )
                .order_by(DuplicateRecord.id.asc())
            )
            .scalars()
            .all()
        )
        dups_by_tx_pk: Dict[int, List[DuplicateRecord]] = {tid: [] for tid in tx_ids}
        for rec in dup_rows:
            if rec.duplicate_transaction_record_id in dups_by_tx_pk:
                dups_by_tx_pk[rec.duplicate_transaction_record_id].append(rec)
            if (
                rec.original_transaction_record_id in dups_by_tx_pk
                and rec.original_transaction_record_id != rec.duplicate_transaction_record_id
            ):
                dups_by_tx_pk[rec.original_transaction_record_id].append(rec)

        items: List[TransactionHistoryItem] = []
        matched_errors_map: Dict[int, List[ValidationError]] = {}
        for tx, ufile in pairs:
            latest_run = latest_runs.get(tx.uploaded_file_id)
            candidate_errs = errors_by_run.get(latest_run.id, []) if latest_run else []
            tx_errs = [e for e in candidate_errs if error_matches_transaction_row(e, tx)]
            matched_errors_map[tx.id] = tx_errs

            err_cnt = sum(1 for e in tx_errs if (e.severity or "ERROR").upper() != "WARNING")
            warn_cnt = sum(1 for e in tx_errs if (e.severity or "").upper() == "WARNING")

            tx_dups = dups_by_tx_pk.get(tx.id, [])
            is_dup_occurrence = any(
                d.duplicate_transaction_record_id == tx.id for d in tx_dups
            )
            is_orig_with_dups = any(
                d.original_transaction_record_id == tx.id for d in tx_dups
            )
            if is_dup_occurrence:
                dup_status = "DUPLICATE"
            elif is_orig_with_dups:
                dup_status = "ORIGINAL_WITH_DUPLICATES"
            else:
                dup_status = "UNIQUE"

            dup_types = sorted({d.duplicate_type for d in tx_dups})

            items.append(
                TransactionHistoryItem(
                    transaction_record_id=tx.id,
                    transaction_id=tx.transaction_id,
                    transaction_type=tx.transaction_type,
                    sender_id=tx.sender_id,
                    receiver_id=tx.receiver_id,
                    transaction_date=tx.transaction_date,
                    product_id=tx.product_id,
                    quantity=tx.quantity,
                    file_id=ufile.id,
                    original_filename=ufile.original_filename,
                    file_format=ufile.file_format,
                    uploaded_at=ufile.created_at,
                    created_at=tx.created_at,
                    validation_status=tx.status,
                    error_count=err_cnt,
                    warning_count=warn_cnt,
                    duplicate_status=dup_status,
                    duplicate_types=dup_types,
                )
            )

        return items, matched_errors_map, dups_by_tx_pk, latest_runs

    def get_transaction_history(
        self,
        db: Session,
        *,
        file_id: Optional[int] = None,
        filename: Optional[str] = None,
        transaction_id: Optional[str] = None,
        transaction_record_id: Optional[int] = None,
        sender_id: Optional[str] = None,
        receiver_id: Optional[str] = None,
        transaction_type: Optional[str] = None,
        file_format: Optional[str] = None,
        validation_status: Optional[str] = None,
        error_code: Optional[str] = None,
        duplicate_type: Optional[str] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        date_field: TxDateFilterField = "created_at",
        sort_by: TxSortField = "created_at",
        sort_order: SortOrder = "desc",
        page: int = 1,
        page_size: int = 20,
    ) -> TransactionHistoryResponse:
        base_stmt = self._build_transaction_history_stmt(
            file_id=file_id,
            filename=filename,
            transaction_id=transaction_id,
            transaction_record_id=transaction_record_id,
            sender_id=sender_id,
            receiver_id=receiver_id,
            transaction_type=transaction_type,
            file_format=file_format,
            validation_status=validation_status,
            error_code=error_code,
            duplicate_type=duplicate_type,
            start_date=start_date,
            end_date=end_date,
            date_field=date_field,
            sort_by=sort_by,
            sort_order=sort_order,
        )
        total = int(db.execute(select(func.count()).select_from(base_stmt.subquery())).scalar_one())
        offset = (page - 1) * page_size
        rows = db.execute(base_stmt.offset(offset).limit(page_size)).all()
        pairs = [(tx, ufile) for tx, ufile in rows]
        items, _, _, _ = self._hydrate_transaction_items(db, pairs)
        return TransactionHistoryResponse(
            pagination=build_pagination_meta(total=total, page=page, page_size=page_size),
            items=items,
        )

    def get_transaction_detail(
        self,
        db: Session,
        transaction_record_id: int,
    ) -> TransactionHistoryDetailResponse:
        row = db.execute(
            select(Transaction, UploadedFile)
            .join(UploadedFile, Transaction.uploaded_file_id == UploadedFile.id)
            .where(Transaction.id == transaction_record_id)
        ).first()
        if not row:
            raise NotFoundError(f"Transaction record with ID {transaction_record_id} not found.")

        tx, ufile = row
        items, errs_map, dups_map, latest_runs = self._hydrate_transaction_items(db, [(tx, ufile)])
        latest_run = latest_runs.get(ufile.id)

        return TransactionHistoryDetailResponse(
            transaction=items[0],
            raw_data=tx.raw_data if isinstance(tx.raw_data, dict) else None,
            latest_validation_run_id=latest_run.id if latest_run else None,
            latest_run_number=latest_run.run_number if latest_run else None,
            validation_issues=[
                PersistedValidationErrorSchema.model_validate(e)
                for e in errs_map.get(tx.id, [])
            ],
            duplicate_records=[
                DuplicateRecordItem.model_validate(d) for d in dups_map.get(tx.id, [])
            ],
        )

    # ── 3. Duplicate History ──────────────────────────────────────────────────
    def _build_duplicate_history_stmt(
        self,
        *,
        file_id: Optional[int] = None,
        transaction_id: Optional[str] = None,
        sender_id: Optional[str] = None,
        receiver_id: Optional[str] = None,
        duplicate_type: Optional[str] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        sort_by: DupSortField = "detected_at",
        sort_order: SortOrder = "desc",
    ) -> Select:
        start_utc, end_utc = parse_utc_date_range(start_date, end_date)
        stmt = select(DuplicateRecord)

        if file_id is not None:
            stmt = stmt.where(
                or_(
                    DuplicateRecord.original_file_id == file_id,
                    DuplicateRecord.duplicate_file_id == file_id,
                )
            )
        if transaction_id and transaction_id.strip():
            norm_tx = normalize_identifier(transaction_id)
            stmt = stmt.where(
                or_(
                    func.upper(func.trim(DuplicateRecord.original_transaction_id)) == norm_tx,
                    func.upper(func.trim(DuplicateRecord.duplicate_transaction_id)) == norm_tx,
                )
            )
        if duplicate_type and duplicate_type.strip():
            d_norm = duplicate_type.strip().upper()
            if d_norm not in {"WITHIN_FILE", "CROSS_FILE"}:
                raise BadRequestError(
                    f"Unsupported duplicate_type '{duplicate_type}'. Allowed: WITHIN_FILE, CROSS_FILE."
                )
            stmt = stmt.where(func.upper(DuplicateRecord.duplicate_type) == d_norm)

        if sender_id and sender_id.strip():
            s_norm = sender_id.strip().upper()
            stmt = stmt.where(
                exists(
                    select(Transaction.id).where(
                        or_(
                            Transaction.id == DuplicateRecord.duplicate_transaction_record_id,
                            Transaction.id == DuplicateRecord.original_transaction_record_id,
                        ),
                        func.upper(func.trim(Transaction.sender_id)) == s_norm,
                    )
                )
            )
        if receiver_id and receiver_id.strip():
            r_norm = receiver_id.strip().upper()
            stmt = stmt.where(
                exists(
                    select(Transaction.id).where(
                        or_(
                            Transaction.id == DuplicateRecord.duplicate_transaction_record_id,
                            Transaction.id == DuplicateRecord.original_transaction_record_id,
                        ),
                        func.upper(func.trim(Transaction.receiver_id)) == r_norm,
                    )
                )
            )

        if start_utc is not None:
            stmt = stmt.where(DuplicateRecord.detected_at >= start_utc)
        if end_utc is not None:
            stmt = stmt.where(DuplicateRecord.detected_at <= end_utc)

        sort_col = (
            DuplicateRecord.detected_at if sort_by == "detected_at" else DuplicateRecord.id
        )
        order_expr = sort_col.asc() if sort_order == "asc" else sort_col.desc()
        return stmt.order_by(order_expr, DuplicateRecord.id.desc())

    def _hydrate_duplicate_items(
        self,
        db: Session,
        records: Sequence[DuplicateRecord],
    ) -> List[DuplicateHistoryItem]:
        if not records:
            return []

        file_ids: Set[int] = set()
        tx_ids: Set[int] = set()
        for rec in records:
            if rec.original_file_id is not None:
                file_ids.add(rec.original_file_id)
            if rec.duplicate_file_id is not None:
                file_ids.add(rec.duplicate_file_id)
            if rec.original_transaction_record_id is not None:
                tx_ids.add(rec.original_transaction_record_id)
            if rec.duplicate_transaction_record_id is not None:
                tx_ids.add(rec.duplicate_transaction_record_id)

        file_names: Dict[int, str] = {}
        if file_ids:
            for fid, fname in db.execute(
                select(UploadedFile.id, UploadedFile.original_filename).where(
                    UploadedFile.id.in_(sorted(file_ids))
                )
            ).all():
                file_names[fid] = fname

        tx_map: Dict[int, Transaction] = {}
        if tx_ids:
            for tx in (
                db.execute(select(Transaction).where(Transaction.id.in_(sorted(tx_ids))))
                .scalars()
                .all()
            ):
                tx_map[tx.id] = tx

        items: List[DuplicateHistoryItem] = []
        for rec in records:
            ref_tx = (
                tx_map.get(rec.duplicate_transaction_record_id)
                if rec.duplicate_transaction_record_id is not None
                else None
            ) or (
                tx_map.get(rec.original_transaction_record_id)
                if rec.original_transaction_record_id is not None
                else None
            )
            items.append(
                DuplicateHistoryItem(
                    id=rec.id,
                    validation_run_id=rec.validation_run_id,
                    duplicate_type=rec.duplicate_type,
                    original_transaction_id=rec.original_transaction_id,
                    duplicate_transaction_id=rec.duplicate_transaction_id,
                    original_transaction_record_id=rec.original_transaction_record_id,
                    duplicate_transaction_record_id=rec.duplicate_transaction_record_id,
                    original_file_id=rec.original_file_id,
                    duplicate_file_id=rec.duplicate_file_id,
                    original_filename=file_names.get(rec.original_file_id) if rec.original_file_id else None,
                    duplicate_filename=file_names.get(rec.duplicate_file_id) if rec.duplicate_file_id else None,
                    sender_id=ref_tx.sender_id if ref_tx else None,
                    receiver_id=ref_tx.receiver_id if ref_tx else None,
                    original_source_location=rec.original_source_location,
                    source_location=rec.source_location,
                    details=rec.details,
                    detected_at=rec.detected_at,
                )
            )
        return items

    def get_duplicate_history(
        self,
        db: Session,
        *,
        file_id: Optional[int] = None,
        transaction_id: Optional[str] = None,
        sender_id: Optional[str] = None,
        receiver_id: Optional[str] = None,
        duplicate_type: Optional[str] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        sort_by: DupSortField = "detected_at",
        sort_order: SortOrder = "desc",
        page: int = 1,
        page_size: int = 20,
    ) -> DuplicateHistoryResponse:
        base_stmt = self._build_duplicate_history_stmt(
            file_id=file_id,
            transaction_id=transaction_id,
            sender_id=sender_id,
            receiver_id=receiver_id,
            duplicate_type=duplicate_type,
            start_date=start_date,
            end_date=end_date,
            sort_by=sort_by,
            sort_order=sort_order,
        )
        total = int(db.execute(select(func.count()).select_from(base_stmt.subquery())).scalar_one())
        offset = (page - 1) * page_size
        rows = list(db.execute(base_stmt.offset(offset).limit(page_size)).scalars().all())
        items = self._hydrate_duplicate_items(db, rows)
        return DuplicateHistoryResponse(
            pagination=build_pagination_meta(total=total, page=page, page_size=page_size),
            items=items,
        )


# Shared singleton instance
history_service = HistoryService()
