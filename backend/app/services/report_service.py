"""
app/services/report_service.py
──────────────────────────────
Read-only reporting and export service for Phase 10:
  • Persisted validation reports (by file ID or specific validation run ID)
    with full historical ValidationRun preservation and SQL GROUP BY breakdowns.
  • System or file-level processing summary reports without SQL join inflation.
  • CSV and JSON exports using identical HistoryService filters and explicit
    export-row-limit enforcement and notification.
"""
import csv
from dataclasses import dataclass
import io
import json
from typing import Any, Dict, List, Literal, Optional, Sequence

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestError, NotFoundError
from app.models.duplicate_record import DuplicateRecord
from app.models.transaction import Transaction
from app.models.uploaded_file import UploadedFile
from app.models.validation_error import ValidationError
from app.models.validation_run import ValidationRun
from app.reports.aggregations import fetch_latest_runs_by_file_ids, parse_utc_date_range
from app.schemas.reports import (
    LabelCount,
    ProcessingSummaryResponse,
    ValidationReportResponse,
    ValidationRunOverview,
)
from app.services.history_service import HistoryService, history_service

DEFAULT_EXPORT_MAX_ROWS = 5000

ExportReportType = Literal["files", "transactions", "duplicates"]
ExportFormat = Literal["csv", "json"]


@dataclass
class ExportResult:
    """Container for rendered CSV/JSON export payload and limit metadata."""

    content: str
    media_type: str
    filename: str
    exported_count: int
    total_matching: int
    export_limit: int
    limit_reached: bool


class ReportService:
    """Read-only analytical reporting and export service."""

    def __init__(self, history: Optional[HistoryService] = None) -> None:
        self._history = history or history_service

    # ── 1. Validation Reports (Read-Only, Preserves All Runs) ─────────────────
    def get_validation_report_for_file(
        self,
        db: Session,
        *,
        file_id: int,
        run_id: Optional[int] = None,
    ) -> ValidationReportResponse:
        uploaded_file = db.get(UploadedFile, file_id)
        if not uploaded_file:
            raise NotFoundError(f"Uploaded file with ID {file_id} not found.")

        all_runs = list(
            db.execute(
                select(ValidationRun)
                .where(ValidationRun.uploaded_file_id == file_id)
                .order_by(ValidationRun.run_number.desc())
            )
            .scalars()
            .all()
        )
        run_history = [
            ValidationRunOverview(
                validation_run_id=r.id,
                run_number=r.run_number,
                validation_status=r.validation_status,
                started_at=r.started_at,
                completed_at=r.completed_at,
                total_transactions=r.total_transactions,
                valid_transactions=r.valid_transactions,
                invalid_transactions=r.invalid_transactions,
                warning_transactions=r.warning_transactions,
                total_errors=r.total_errors,
            )
            for r in all_runs
        ]

        if not all_runs:
            if run_id is not None:
                raise NotFoundError(
                    f"Validation run ID {run_id} not found for uploaded file ID {file_id}."
                )
            return ValidationReportResponse(
                scope="FILE",
                file_id=uploaded_file.id,
                original_filename=uploaded_file.original_filename,
                file_format=uploaded_file.file_format,
                validation_run_id=None,
                run_number=None,
                is_latest_run=None,
                validation_status="NOT_VALIDATED",
                total_validation_runs=0,
                run_history=[],
            )

        if run_id is not None:
            target_run = next((r for r in all_runs if r.id == run_id), None)
            if target_run is None:
                raise NotFoundError(
                    f"Validation run ID {run_id} not found for uploaded file ID {file_id}."
                )
            scope: Literal["FILE", "VALIDATION_RUN"] = "VALIDATION_RUN"
        else:
            target_run = all_runs[0]
            scope = "FILE"

        return self._build_validation_report(
            db,
            uploaded_file=uploaded_file,
            target_run=target_run,
            latest_run_id=all_runs[0].id,
            run_history=run_history,
            scope=scope,
        )

    def get_validation_report_for_run(
        self,
        db: Session,
        *,
        run_id: int,
    ) -> ValidationReportResponse:
        target_run = db.get(ValidationRun, run_id)
        if not target_run:
            raise NotFoundError(f"Validation run with ID {run_id} not found.")
        return self.get_validation_report_for_file(
            db,
            file_id=target_run.uploaded_file_id,
            run_id=run_id,
        )

    def _build_validation_report(
        self,
        db: Session,
        *,
        uploaded_file: UploadedFile,
        target_run: ValidationRun,
        latest_run_id: int,
        run_history: List[ValidationRunOverview],
        scope: Literal["FILE", "VALIDATION_RUN"],
    ) -> ValidationReportResponse:
        code_rows = db.execute(
            select(ValidationError.error_code, func.count(ValidationError.id))
            .where(ValidationError.validation_run_id == target_run.id)
            .group_by(ValidationError.error_code)
            .order_by(func.count(ValidationError.id).desc(), ValidationError.error_code.asc())
        ).all()

        sev_rows = db.execute(
            select(ValidationError.severity, func.count(ValidationError.id))
            .where(ValidationError.validation_run_id == target_run.id)
            .group_by(ValidationError.severity)
            .order_by(func.count(ValidationError.id).desc(), ValidationError.severity.asc())
        ).all()

        cat_rows = db.execute(
            select(ValidationError.error_category, func.count(ValidationError.id))
            .where(ValidationError.validation_run_id == target_run.id)
            .group_by(ValidationError.error_category)
            .order_by(func.count(ValidationError.id).desc(), ValidationError.error_category.asc())
        ).all()

        sev_dict = {str(sev).upper(): int(cnt) for sev, cnt in sev_rows}
        total_warnings = sev_dict.get("WARNING", 0)

        return ValidationReportResponse(
            scope=scope,
            file_id=uploaded_file.id,
            original_filename=uploaded_file.original_filename,
            file_format=uploaded_file.file_format,
            validation_run_id=target_run.id,
            run_number=target_run.run_number,
            is_latest_run=(target_run.id == latest_run_id),
            validation_status=target_run.validation_status,
            started_at=target_run.started_at,
            completed_at=target_run.completed_at,
            total_transactions=target_run.total_transactions,
            valid_transactions=target_run.valid_transactions,
            invalid_transactions=target_run.invalid_transactions,
            warning_transactions=target_run.warning_transactions,
            total_errors=target_run.total_errors,
            total_warnings=total_warnings,
            by_error_code=[LabelCount(label=str(c), count=int(n)) for c, n in code_rows],
            by_severity=[LabelCount(label=str(s), count=int(n)) for s, n in sev_rows],
            by_category=[LabelCount(label=str(cat), count=int(n)) for cat, n in cat_rows],
            total_validation_runs=len(run_history),
            run_history=run_history,
        )

    # ── 2. Processing Summary Report ──────────────────────────────────────────
    def get_processing_summary(
        self,
        db: Session,
        *,
        file_id: Optional[int] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
    ) -> ProcessingSummaryResponse:
        start_utc, end_utc = parse_utc_date_range(start_date, end_date)

        file_stmt = select(UploadedFile)
        if file_id is not None:
            uploaded_file = db.get(UploadedFile, file_id)
            if not uploaded_file:
                raise NotFoundError(f"Uploaded file with ID {file_id} not found.")
            file_stmt = file_stmt.where(UploadedFile.id == file_id)
        if start_utc is not None:
            file_stmt = file_stmt.where(UploadedFile.created_at >= start_utc)
        if end_utc is not None:
            file_stmt = file_stmt.where(UploadedFile.created_at <= end_utc)

        files = list(db.execute(file_stmt).scalars().all())
        file_ids = [f.id for f in files]
        scope: Literal["SYSTEM", "FILE"] = "FILE" if file_id is not None else "SYSTEM"

        if not file_ids:
            return ProcessingSummaryResponse(
                scope=scope,
                file_id=file_id,
                start_date_utc=start_utc,
                end_date_utc=end_utc,
            )

        latest_runs, run_counts = fetch_latest_runs_by_file_ids(db, file_ids)
        total_runs = sum(run_counts.values())
        validated_files = len(latest_runs)
        unvalidated_files = len(files) - validated_files

        breakdown: Dict[str, int] = {}
        if unvalidated_files > 0:
            breakdown["NOT_VALIDATED"] = unvalidated_files
        for run in latest_runs.values():
            breakdown[run.validation_status] = breakdown.get(run.validation_status, 0) + 1

        # Distinct persisted Transaction counts grouped by status
        tx_status_rows = db.execute(
            select(Transaction.status, func.count(Transaction.id))
            .where(Transaction.uploaded_file_id.in_(file_ids))
            .group_by(Transaction.status)
        ).all()
        tx_status_counts = {str(st).upper(): int(cnt) for st, cnt in tx_status_rows}
        total_tx = sum(tx_status_counts.values())
        valid_tx = tx_status_counts.get("VALID", 0)
        invalid_tx = tx_status_counts.get("INVALID", 0)
        warning_tx = tx_status_counts.get("WARNING", 0)

        # Validation issue counts across latest run per file in scope
        latest_run_ids = [r.id for r in latest_runs.values()]
        total_errors = 0
        total_warnings = 0
        if latest_run_ids:
            issue_rows = db.execute(
                select(ValidationError.severity, func.count(ValidationError.id))
                .where(ValidationError.validation_run_id.in_(latest_run_ids))
                .group_by(ValidationError.severity)
            ).all()
            issue_map = {str(sev).upper(): int(cnt) for sev, cnt in issue_rows}
            total_errors = sum(cnt for sev, cnt in issue_map.items() if sev != "WARNING")
            total_warnings = issue_map.get("WARNING", 0)

        # Duplicate counts strictly scoped without join multiplication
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
        # For FILE scope: duplicates involving the file; for SYSTEM scope: deduplicated records
        seen_dup_ids = set()
        within_cnt = 0
        cross_cnt = 0
        dup_tx_record_ids = set()
        for rec in dup_rows:
            if rec.id in seen_dup_ids:
                continue
            seen_dup_ids.add(rec.id)
            if rec.duplicate_type == "WITHIN_FILE":
                within_cnt += 1
            elif rec.duplicate_type == "CROSS_FILE":
                cross_cnt += 1
            if rec.duplicate_transaction_record_id is not None and (
                rec.duplicate_file_id in file_ids
            ):
                dup_tx_record_ids.add(rec.duplicate_transaction_record_id)

        latest_upload_at = max((f.created_at for f in files), default=None)
        val_times = [
            (r.completed_at or r.started_at) for r in latest_runs.values() if (r.completed_at or r.started_at)
        ]
        latest_validation_at = max(val_times, default=None)

        return ProcessingSummaryResponse(
            scope=scope,
            file_id=file_id,
            start_date_utc=start_utc,
            end_date_utc=end_utc,
            total_files=len(files),
            validated_files=validated_files,
            unvalidated_files=unvalidated_files,
            file_validation_breakdown=breakdown,
            total_transactions=total_tx,
            valid_transactions=valid_tx,
            invalid_transactions=invalid_tx,
            warning_transactions=warning_tx,
            duplicate_transactions=len(dup_tx_record_ids),
            total_validation_runs=total_runs,
            total_validation_errors=total_errors,
            total_validation_warnings=total_warnings,
            within_file_duplicates=within_cnt,
            cross_file_duplicates=cross_cnt,
            latest_upload_at=latest_upload_at,
            latest_validation_at=latest_validation_at,
        )

    # ── 3. CSV / JSON Export (Exact Same Filters + Limit Communication) ───────
    def export_report(
        self,
        db: Session,
        *,
        report_type: ExportReportType,
        export_format: ExportFormat = "csv",
        max_rows: int = DEFAULT_EXPORT_MAX_ROWS,
        file_id: Optional[int] = None,
        filename: Optional[str] = None,
        file_format: Optional[str] = None,
        transaction_id: Optional[str] = None,
        transaction_record_id: Optional[int] = None,
        sender_id: Optional[str] = None,
        receiver_id: Optional[str] = None,
        transaction_type: Optional[str] = None,
        validation_status: Optional[str] = None,
        error_code: Optional[str] = None,
        duplicate_type: Optional[str] = None,
        has_duplicates: Optional[bool] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
    ) -> ExportResult:
        if max_rows < 1:
            raise BadRequestError("Export row limit 'max_rows' must be at least 1.")

        if report_type == "files":
            stmt = self._history._build_file_history_stmt(
                file_id=file_id,
                filename=filename,
                file_format=file_format,
                validation_status=validation_status,
                has_duplicates=has_duplicates,
                start_date=start_date,
                end_date=end_date,
            )
            total_matching = int(
                db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
            )
            raw_rows = list(db.execute(stmt.limit(max_rows + 1)).scalars().all())
            limit_reached = len(raw_rows) > max_rows
            hydrated = self._history._hydrate_file_history_items(db, raw_rows[:max_rows])
            records = [item.model_dump(mode="json") for item in hydrated]

        elif report_type == "transactions":
            stmt = self._history._build_transaction_history_stmt(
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
            )
            total_matching = int(
                db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
            )
            raw_pairs = db.execute(stmt.limit(max_rows + 1)).all()
            limit_reached = len(raw_pairs) > max_rows
            pairs = [(tx, uf) for tx, uf in raw_pairs[:max_rows]]
            hydrated, _, _, _ = self._history._hydrate_transaction_items(db, pairs)
            records = [item.model_dump(mode="json") for item in hydrated]

        elif report_type == "duplicates":
            stmt = self._history._build_duplicate_history_stmt(
                file_id=file_id,
                transaction_id=transaction_id,
                sender_id=sender_id,
                receiver_id=receiver_id,
                duplicate_type=duplicate_type,
                start_date=start_date,
                end_date=end_date,
            )
            total_matching = int(
                db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
            )
            raw_rows = list(db.execute(stmt.limit(max_rows + 1)).scalars().all())
            limit_reached = len(raw_rows) > max_rows
            hydrated = self._history._hydrate_duplicate_items(db, raw_rows[:max_rows])
            records = [item.model_dump(mode="json") for item in hydrated]

        else:
            raise BadRequestError(
                f"Unsupported report_type '{report_type}'. Allowed: files, transactions, duplicates."
            )

        exported_count = len(records)

        if export_format == "json":
            payload = {
                "report_type": report_type,
                "exported_count": exported_count,
                "total_matching": total_matching,
                "export_limit": max_rows,
                "limit_reached": limit_reached,
                "items": records,
            }
            return ExportResult(
                content=json.dumps(payload, indent=2),
                media_type="application/json",
                filename=f"{report_type}_report.json",
                exported_count=exported_count,
                total_matching=total_matching,
                export_limit=max_rows,
                limit_reached=limit_reached,
            )

        # Render clean RFC 4180 CSV
        output = io.StringIO()
        fieldnames = self._csv_fieldnames(report_type, records)
        writer = csv.DictWriter(output, fieldnames=fieldnames)
        writer.writeheader()
        for row in records:
            flat_row = {
                k: (", ".join(str(x) for x in v) if isinstance(v, list) else v)
                for k, v in row.items()
            }
            writer.writerow(flat_row)

        return ExportResult(
            content=output.getvalue(),
            media_type="text/csv; charset=utf-8",
            filename=f"{report_type}_report.csv",
            exported_count=exported_count,
            total_matching=total_matching,
            export_limit=max_rows,
            limit_reached=limit_reached,
        )

    @staticmethod
    def _csv_fieldnames(
        report_type: ExportReportType,
        records: Sequence[Dict[str, Any]],
    ) -> List[str]:
        if records:
            return list(records[0].keys())
        defaults = {
            "files": [
                "file_id",
                "original_filename",
                "file_format",
                "file_size",
                "uploaded_at",
                "upload_status",
                "parsing_status",
                "latest_validation_status",
                "duplicate_status",
                "extracted_transaction_count",
                "validation_run_count",
                "duplicate_count",
            ],
            "transactions": [
                "transaction_record_id",
                "transaction_id",
                "transaction_type",
                "sender_id",
                "receiver_id",
                "transaction_date",
                "product_id",
                "quantity",
                "file_id",
                "original_filename",
                "validation_status",
                "error_count",
                "warning_count",
                "duplicate_status",
            ],
            "duplicates": [
                "id",
                "validation_run_id",
                "duplicate_type",
                "original_transaction_id",
                "duplicate_transaction_id",
                "original_file_id",
                "duplicate_file_id",
                "original_filename",
                "duplicate_filename",
                "sender_id",
                "receiver_id",
                "detected_at",
            ],
        }
        return defaults[report_type]


# Shared singleton instance
report_service = ReportService()
