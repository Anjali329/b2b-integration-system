"""
app/services/troubleshooting_service.py
───────────────────────────────────────
Read-only service orchestrating Phase 9 transaction troubleshooting by reading
persisted ValidationRun, ValidationError, DuplicateRecord, and Transaction rows
from PostgreSQL and delegating diagnosis to TroubleshootingEngine.
"""
from typing import Dict, List, Optional, Sequence, Set

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.core.logging_config import get_logger
from app.models.duplicate_record import DuplicateRecord
from app.models.transaction import Transaction
from app.models.uploaded_file import UploadedFile
from app.models.validation_error import ValidationError
from app.models.validation_run import ValidationRun
from app.schemas.troubleshooting import (
    FileTroubleshootingResponse,
    TransactionTroubleshootingResponse,
    TroubleshootingCatalogResponse,
    TroubleshootingRuleCatalogItem,
    TroubleshootingStatus,
    TroubleshootingSummary,
)
from app.troubleshooting.catalog import list_catalog_entries
from app.troubleshooting.engine import TroubleshootingEngine, troubleshooting_engine

logger = get_logger("app.services.troubleshooting_service")


class TroubleshootingService:
    """Read-only service generating human-readable troubleshooting reports."""

    def __init__(self, engine: Optional[TroubleshootingEngine] = None) -> None:
        self._engine = engine or troubleshooting_engine

    def _load_partner_lookup(
        self,
        db: Session,
        duplicate_records: Sequence[DuplicateRecord],
    ) -> Dict[int, Transaction]:
        """Loads referenced Transaction rows cleanly in a single batched query."""
        tx_ids: Set[int] = set()
        for rec in duplicate_records:
            if rec.original_transaction_record_id is not None:
                tx_ids.add(rec.original_transaction_record_id)
            if rec.duplicate_transaction_record_id is not None:
                tx_ids.add(rec.duplicate_transaction_record_id)

        if not tx_ids:
            return {}

        rows = list(
            db.execute(select(Transaction).where(Transaction.id.in_(sorted(tx_ids))))
            .scalars()
            .all()
        )
        return {row.id: row for row in rows}

    def _build_file_response(
        self,
        db: Session,
        *,
        uploaded_file: UploadedFile,
        target_run: ValidationRun,
    ) -> FileTroubleshootingResponse:
        errors = list(
            db.execute(
                select(ValidationError)
                .where(ValidationError.validation_run_id == target_run.id)
                .order_by(ValidationError.id.asc())
            )
            .scalars()
            .all()
        )

        # Include duplicate records linked to this validation run OR involving this file
        # as either the original file or duplicate file (cross-file traceability).
        duplicates = list(
            db.execute(
                select(DuplicateRecord)
                .where(
                    or_(
                        DuplicateRecord.validation_run_id == target_run.id,
                        DuplicateRecord.duplicate_file_id == uploaded_file.id,
                        DuplicateRecord.original_file_id == uploaded_file.id,
                    )
                )
                .order_by(DuplicateRecord.id.asc())
            )
            .scalars()
            .all()
        )

        partner_lookup = self._load_partner_lookup(db, duplicates)
        items, summary = self._engine.build_guidance_and_summary(
            validation_errors=errors,
            duplicate_records=duplicates,
            focus_file_id=uploaded_file.id,
            partner_lookup=partner_lookup,
        )

        t_status: TroubleshootingStatus = (
            "HEALTHY" if summary.total_items == 0 else "ISSUES_FOUND"
        )
        msg = (
            "No validation errors, warnings, or duplicate transactions detected for this run."
            if t_status == "HEALTHY"
            else f"Found {summary.total_items} troubleshooting item(s) across validation and duplicate checks."
        )

        return FileTroubleshootingResponse(
            file_id=uploaded_file.id,
            original_filename=uploaded_file.original_filename,
            file_format=uploaded_file.file_format,
            validation_run_id=target_run.id,
            run_number=target_run.run_number,
            troubleshooting_status=t_status,
            message=msg,
            summary=summary,
            items=items,
        )

    def troubleshoot_file(
        self,
        db: Session,
        file_id: int,
        run_id: Optional[int] = None,
    ) -> FileTroubleshootingResponse:
        """
        Generates a troubleshooting report for an uploaded file.
        Returns NOT_VALIDATED when the file has not yet been validated.
        """
        uploaded_file = db.get(UploadedFile, file_id)
        if not uploaded_file:
            raise NotFoundError(f"Uploaded file with ID {file_id} not found.")

        if run_id is not None:
            target_run = db.execute(
                select(ValidationRun).where(
                    ValidationRun.id == run_id,
                    ValidationRun.uploaded_file_id == file_id,
                )
            ).scalar_one_or_none()
            if not target_run:
                raise NotFoundError(
                    f"Validation run ID {run_id} not found for uploaded file ID {file_id}."
                )
        else:
            target_run = db.execute(
                select(ValidationRun)
                .where(ValidationRun.uploaded_file_id == file_id)
                .order_by(ValidationRun.run_number.desc())
                .limit(1)
            ).scalar_one_or_none()

        if target_run is None:
            return FileTroubleshootingResponse(
                file_id=uploaded_file.id,
                original_filename=uploaded_file.original_filename,
                file_format=uploaded_file.file_format,
                validation_run_id=None,
                run_number=None,
                troubleshooting_status="NOT_VALIDATED",
                message=(
                    f"File ID {file_id} has not been validated yet. "
                    f"Run POST /api/files/{file_id}/validate to inspect errors and duplicates."
                ),
                summary=TroubleshootingSummary(),
                items=[],
            )

        return self._build_file_response(
            db,
            uploaded_file=uploaded_file,
            target_run=target_run,
        )

    def troubleshoot_validation_run(
        self,
        db: Session,
        run_id: int,
    ) -> FileTroubleshootingResponse:
        """Generates a troubleshooting report directly for a specific ValidationRun ID."""
        target_run = db.get(ValidationRun, run_id)
        if not target_run:
            raise NotFoundError(f"Validation run with ID {run_id} not found.")

        uploaded_file = db.get(UploadedFile, target_run.uploaded_file_id)
        if not uploaded_file:
            raise NotFoundError(
                f"Parent uploaded file ID {target_run.uploaded_file_id} not found."
            )

        return self._build_file_response(
            db,
            uploaded_file=uploaded_file,
            target_run=target_run,
        )

    def troubleshoot_transaction(
        self,
        db: Session,
        transaction_record_id: int,
        run_id: Optional[int] = None,
    ) -> TransactionTroubleshootingResponse:
        """
        Generates a troubleshooting report for a single persisted Transaction row.
        Retrieves duplicate records using BOTH original_transaction_record_id and
        duplicate_transaction_record_id rather than relying solely on transaction_id.
        """
        tx_row = db.get(Transaction, transaction_record_id)
        if not tx_row:
            raise NotFoundError(
                f"Transaction record with ID {transaction_record_id} not found."
            )

        if run_id is not None:
            target_run = db.execute(
                select(ValidationRun).where(
                    ValidationRun.id == run_id,
                    ValidationRun.uploaded_file_id == tx_row.uploaded_file_id,
                )
            ).scalar_one_or_none()
            if not target_run:
                raise NotFoundError(
                    f"Validation run ID {run_id} not found for transaction record ID {transaction_record_id}."
                )
        else:
            target_run = db.execute(
                select(ValidationRun)
                .where(ValidationRun.uploaded_file_id == tx_row.uploaded_file_id)
                .order_by(ValidationRun.run_number.desc())
                .limit(1)
            ).scalar_one_or_none()

        if target_run is None:
            return TransactionTroubleshootingResponse(
                transaction_record_id=tx_row.id,
                file_id=tx_row.uploaded_file_id,
                transaction_id=tx_row.transaction_id,
                transaction_type=tx_row.transaction_type,
                sender_id=tx_row.sender_id,
                receiver_id=tx_row.receiver_id,
                validation_run_id=None,
                run_number=None,
                troubleshooting_status="NOT_VALIDATED",
                message=(
                    f"Parent file ID {tx_row.uploaded_file_id} has not been validated yet."
                ),
                summary=TroubleshootingSummary(),
                items=[],
            )

        raw_errors = list(
            db.execute(
                select(ValidationError)
                .where(
                    ValidationError.validation_run_id == target_run.id,
                    ValidationError.transaction_id == tx_row.transaction_id,
                )
                .order_by(ValidationError.id.asc())
            )
            .scalars()
            .all()
        )

        # If this is an EDI 850 line with a known po_line_number, narrow line-specific PO1 errors
        po_line_no = (
            str(tx_row.raw_data.get("po_line_number")).strip()
            if isinstance(tx_row.raw_data, dict) and tx_row.raw_data.get("po_line_number")
            else None
        )
        if po_line_no:
            expected_loc = f"PO1 line {po_line_no}"
            errors = [
                e
                for e in raw_errors
                if not e.source_location
                or not e.source_location.startswith("PO1 line ")
                or e.source_location == expected_loc
            ]
        else:
            errors = raw_errors

        # Strictly correlate duplicates using exact DB transaction row primary keys
        duplicates = list(
            db.execute(
                select(DuplicateRecord)
                .where(
                    or_(
                        DuplicateRecord.original_transaction_record_id == tx_row.id,
                        DuplicateRecord.duplicate_transaction_record_id == tx_row.id,
                    )
                )
                .order_by(DuplicateRecord.id.asc())
            )
            .scalars()
            .all()
        )

        partner_lookup = self._load_partner_lookup(db, duplicates)
        partner_lookup[tx_row.id] = tx_row

        items, summary = self._engine.build_guidance_and_summary(
            validation_errors=errors,
            duplicate_records=duplicates,
            focus_tx_record_id=tx_row.id,
            partner_lookup=partner_lookup,
        )

        t_status: TroubleshootingStatus = (
            "HEALTHY" if summary.total_items == 0 else "ISSUES_FOUND"
        )
        msg = (
            f"No validation issues or duplicate links found for transaction record ID {tx_row.id}."
            if t_status == "HEALTHY"
            else f"Found {summary.total_items} troubleshooting item(s) for transaction record ID {tx_row.id}."
        )

        return TransactionTroubleshootingResponse(
            transaction_record_id=tx_row.id,
            file_id=tx_row.uploaded_file_id,
            transaction_id=tx_row.transaction_id,
            transaction_type=tx_row.transaction_type,
            sender_id=tx_row.sender_id,
            receiver_id=tx_row.receiver_id,
            validation_run_id=target_run.id,
            run_number=target_run.run_number,
            troubleshooting_status=t_status,
            message=msg,
            summary=summary,
            items=items,
        )

    def list_supported_rules(self) -> TroubleshootingCatalogResponse:
        """Returns all deterministic rules registered in the troubleshooting catalog."""
        entries = list_catalog_entries()
        return TroubleshootingCatalogResponse(
            total_rules=len(entries),
            rules=[
                TroubleshootingRuleCatalogItem(
                    code=e.code,
                    title=e.title,
                    classification=e.classification,
                    human_explanation=e.human_explanation,
                    possible_causes=list(e.possible_causes),
                    what_to_check=list(e.what_to_check),
                    recommended_actions=list(e.recommended_actions),
                )
                for e in entries
            ],
        )


# Shared singleton instance
troubleshooting_service = TroubleshootingService()
