"""
app/services/validation_service.py
──────────────────────────────────
Service layer orchestrating end-to-end file validation:
  1. Invokes ParserService to extract CommonTransaction records.
  2. Executes TransactionValidationEngine on all extracted records.
  3. Persists immutable ValidationRun and ValidationError records in PostgreSQL.
  4. Persists normalized Transaction records (if not yet recorded for the file).
  5. Exposes validation run history for troubleshooting and auditability.
"""
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import math
from typing import List, Optional, Sequence, Tuple

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import AppException, NotFoundError, ValidationAppError
from app.core.logging_config import get_logger
from app.models.transaction import Transaction
from app.models.uploaded_file import UploadedFile
from app.models.validation_error import ValidationError
from app.models.validation_run import ValidationRun
from app.schemas.duplicate import DuplicateDetectionSummary, DuplicateRecordItem
from app.schemas.transaction import CommonTransaction, ParseFileResponse
from app.schemas.validation import (
    FileValidationHistoryResponse,
    FileValidationResponse,
    RunValidationStatus,
    TransactionValidationResult,
    ValidationRunHistoryItem,
    ValidationSummary,
)
from app.services.duplicate_service import duplicate_service
from app.services.parser_service import parser_service
from app.validators.duplicate_detector import normalize_identifier
from app.validators.engine import TransactionValidationEngine, validation_engine
from app.validators.rules import parse_transaction_date_value

logger = get_logger("app.services.validation_service")


def _safe_db_datetime(raw_date: Optional[str]) -> Optional[datetime]:
    """Converts normalized date strings to UTC datetime for Transaction persistence."""
    parsed_date, err = parse_transaction_date_value(raw_date)
    if err or parsed_date is None:
        return None
    return datetime(parsed_date.year, parsed_date.month, parsed_date.day, tzinfo=timezone.utc)


def _safe_db_quantity(raw_qty: object) -> Optional[Decimal]:
    """Converts numeric quantity safely to Decimal for Transaction persistence."""
    if raw_qty is None or isinstance(raw_qty, bool):
        return None
    if isinstance(raw_qty, float) and (math.isnan(raw_qty) or math.isinf(raw_qty)):
        return None
    try:
        dec = Decimal(str(raw_qty))
        return dec if dec.is_finite() else None
    except (InvalidOperation, ValueError):
        return None


class ValidationService:
    """Orchestrates transaction validation and persistence workflows."""

    def __init__(self, engine: Optional[TransactionValidationEngine] = None) -> None:
        self._engine = engine or validation_engine

    def validate_transactions(
        self,
        transactions: Sequence[CommonTransaction],
    ) -> Tuple[List[TransactionValidationResult], ValidationSummary, RunValidationStatus]:
        """Validates an in-memory sequence of CommonTransaction objects without DB side effects."""
        return self._engine.validate_transactions(transactions)

    def validate_file(self, db: Session, file_id: int) -> FileValidationResponse:
        """
        Parses and validates an uploaded file identified by file_id, then persists
        the ValidationRun, ValidationErrors, and (if first run) Transactions.
        """
        # 1. Parse file using existing Phase 5/6 pipeline (raises NotFoundError/BadRequestError cleanly)
        parse_result: ParseFileResponse = parser_service.parse_file(db=db, file_id=file_id)

        # Preserve clear boundary between parsing failure and business validation
        if parse_result.status == "FAILED" or not parse_result.transactions:
            logger.warning(
                f"Validation aborted for file ID {file_id}: no parsed transactions available "
                f"(parse_status={parse_result.status})."
            )
            raise ValidationAppError(
                message=(
                    f"File ID {file_id} could not be parsed into transactions for validation."
                ),
                details=[err.model_dump() for err in parse_result.errors] or None,
            )

        started_at = datetime.now(timezone.utc)

        # 2. Execute validation rules on all normalized CommonTransaction items
        try:
            results, summary, run_status = self._engine.validate_transactions(
                parse_result.transactions
            )
        except Exception as exc:
            logger.exception(f"Unexpected validation engine error for file ID {file_id}: {exc}")
            raise AppException(
                message="Transaction validation failed due to an unexpected internal error.",
                status_code=500,
                error_code="VALIDATION_ENGINE_ERROR",
            ) from exc

        completed_at = datetime.now(timezone.utc)

        # 3. Persist ValidationRun, ValidationErrors, and parsed Transactions atomically
        try:
            max_run_stmt = select(func.coalesce(func.max(ValidationRun.run_number), 0)).where(
                ValidationRun.uploaded_file_id == file_id
            )
            next_run_number = int(db.execute(max_run_stmt).scalar_one()) + 1

            validation_run = ValidationRun(
                uploaded_file_id=file_id,
                run_number=next_run_number,
                started_at=started_at,
                completed_at=completed_at,
                validation_status=run_status,
                total_transactions=summary.total_transactions,
                valid_transactions=summary.valid_transactions,
                invalid_transactions=summary.invalid_transactions,
                warning_transactions=summary.warning_transactions,
                total_errors=summary.total_errors,
            )
            db.add(validation_run)
            db.flush()  # Populate validation_run.id before adding child records

            for tx_result in results:
                for issue in tx_result.issues:
                    db.add(
                        ValidationError(
                            validation_run_id=validation_run.id,
                            transaction_id=issue.transaction_id,
                            error_code=issue.code[:50],
                            error_category=issue.error_category[:50],
                            severity=issue.severity[:20],
                            field_name=issue.field_name[:100] if issue.field_name else None,
                            actual_value=issue.actual_value,
                            expected_value=issue.expected_value,
                            source_location=issue.source_location[:100] if issue.source_location else None,
                            description=issue.message,
                            suggested_resolution=issue.suggested_resolution,
                        )
                    )

            # Persist normalized Transaction rows on first validation pass for this file
            existing_txs = list(
                db.execute(
                    select(Transaction)
                    .where(Transaction.uploaded_file_id == file_id)
                    .order_by(Transaction.id.asc())
                )
                .scalars()
                .all()
            )
            if not existing_txs:
                persisted_transactions: List[Transaction] = []
                for tx_result in results:
                    tx = tx_result.transaction
                    raw_data = tx.raw_data if isinstance(tx.raw_data, dict) else {}
                    tx_type = str(
                        raw_data.get("transaction_type") or parse_result.file_format or "UNKNOWN"
                    )[:50]
                    raw_tx_id = (tx.transaction_id or "UNKNOWN")[:100]
                    tx_row = Transaction(
                        uploaded_file_id=file_id,
                        transaction_id=raw_tx_id,
                        normalized_transaction_id=normalize_identifier(raw_tx_id)[:100] or None,
                        transaction_type=tx_type,
                        sender_id=tx.sender_id[:100] if tx.sender_id else None,
                        receiver_id=tx.receiver_id[:100] if tx.receiver_id else None,
                        transaction_date=_safe_db_datetime(tx.transaction_date),
                        product_id=tx.product_id[:100] if tx.product_id else None,
                        quantity=_safe_db_quantity(tx.quantity),
                        status=tx_result.status[:30],
                        raw_data=tx.raw_data,
                    )
                    db.add(tx_row)
                    persisted_transactions.append(tx_row)
                db.flush()  # Assign primary keys before linking DuplicateRecord rows
            else:
                persisted_transactions = existing_txs

            # Execute Phase 8 duplicate detection (within-file + cross-file) & persist idempotently
            duplicate_summary, duplicate_items = duplicate_service.detect_and_persist_for_run(
                db=db,
                file_id=file_id,
                validation_run_id=validation_run.id,
                transactions=parse_result.transactions,
                persisted_transactions=persisted_transactions,
            )

            db.commit()
            db.refresh(validation_run)
        except SQLAlchemyError as exc:
            db.rollback()
            logger.exception(
                f"Database error while persisting validation run for file ID {file_id}: {exc}"
            )
            raise AppException(
                message="Failed to persist validation results to the database.",
                status_code=500,
                error_code="DATABASE_PERSISTENCE_ERROR",
            ) from exc

        logger.info(
            f"Validation run #{validation_run.run_number} (id={validation_run.id}) completed for "
            f"file ID {file_id}: status={run_status}, total={summary.total_transactions}, "
            f"valid={summary.valid_transactions}, invalid={summary.invalid_transactions}, "
            f"warnings={summary.warning_transactions}"
        )

        return FileValidationResponse(
            validation_run_id=validation_run.id,
            run_number=validation_run.run_number,
            file_id=file_id,
            file_format=parse_result.file_format,
            validation_status=run_status,
            started_at=validation_run.started_at,
            completed_at=validation_run.completed_at or completed_at,
            summary=summary,
            results=results,
            parsing_errors=parse_result.errors,
            parsing_warnings=parse_result.warnings,
            duplicate_summary=duplicate_summary,
            duplicates=duplicate_items,
        )

    def get_file_validation_history(
        self,
        db: Session,
        file_id: int,
    ) -> FileValidationHistoryResponse:
        """Retrieves all historical validation runs and issues for an uploaded file."""
        uploaded_file = db.get(UploadedFile, file_id)
        if not uploaded_file:
            raise NotFoundError(f"Uploaded file with ID {file_id} not found.")

        stmt = (
            select(ValidationRun)
            .where(ValidationRun.uploaded_file_id == file_id)
            .options(selectinload(ValidationRun.validation_errors))
            .order_by(ValidationRun.run_number.desc())
        )
        runs = list(db.execute(stmt).scalars().all())
        return FileValidationHistoryResponse(
            file_id=file_id,
            total_runs=len(runs),
            runs=[ValidationRunHistoryItem.model_validate(run) for run in runs],
        )


# Singleton instance
validation_service = ValidationService()
