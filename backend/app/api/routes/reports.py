"""
app/api/routes/reports.py
─────────────────────────
Read-only API endpoints for Phase 10 Validation Reports, Processing Summaries,
and CSV/JSON Report Exports:
  • GET /validation/files/{file_id} — Validation report for a file (latest or ?run_id=)
  • GET /validation/runs/{run_id}   — Validation report for a specific ValidationRun
  • GET /summary                    — System or file-level processing summary
  • GET /export                     — CSV or JSON export sharing exact history filters
"""
from typing import Optional
from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.schemas.reports import (
    ProcessingSummaryResponse,
    ValidationReportResponse,
)
from app.services.report_service import (
    DEFAULT_EXPORT_MAX_ROWS,
    ExportFormat,
    ExportReportType,
    report_service,
)

router = APIRouter(tags=["Reports"])


@router.get(
    "/validation/files/{file_id}",
    response_model=ValidationReportResponse,
    status_code=status.HTTP_200_OK,
    summary="Get persisted validation report for a file",
    description=(
        "Generates a read-only validation report from persisted ValidationRun and ValidationError "
        "records without rerunning validation. Explicitly returns NOT_VALIDATED if unvalidated."
    ),
)
def get_file_validation_report(
    file_id: int,
    run_id: Optional[int] = Query(None, ge=1, description="Optional specific ValidationRun ID"),
    db: Session = Depends(get_db),
) -> ValidationReportResponse:
    return report_service.get_validation_report_for_file(db=db, file_id=file_id, run_id=run_id)


@router.get(
    "/validation/runs/{run_id}",
    response_model=ValidationReportResponse,
    status_code=status.HTTP_200_OK,
    summary="Get persisted validation report for a validation run",
    description="Generates a read-only validation report for a specific historical ValidationRun.",
)
def get_run_validation_report(
    run_id: int,
    db: Session = Depends(get_db),
) -> ValidationReportResponse:
    return report_service.get_validation_report_for_run(db=db, run_id=run_id)


@router.get(
    "/summary",
    response_model=ProcessingSummaryResponse,
    status_code=status.HTTP_200_OK,
    summary="Get processing summary report",
    description=(
        "Returns read-only aggregated processing metrics across the whole system or scoped "
        "to a specific file_id and/or UTC date range."
    ),
)
def get_processing_summary(
    file_id: Optional[int] = Query(None, ge=1, description="Optional file ID filter"),
    start_date: Optional[str] = Query(None, description="Inclusive UTC start date/datetime"),
    end_date: Optional[str] = Query(None, description="Inclusive UTC end date/datetime"),
    db: Session = Depends(get_db),
) -> ProcessingSummaryResponse:
    return report_service.get_processing_summary(
        db=db,
        file_id=file_id,
        start_date=start_date,
        end_date=end_date,
    )


@router.get(
    "/export",
    status_code=status.HTTP_200_OK,
    summary="Export filtered historical reports as CSV or JSON",
    description=(
        "Exports filtered file, transaction, or duplicate history in CSV or JSON format "
        "using identical filter rules and an explicit max row cap (X-Export-Truncated)."
    ),
)
def export_report(
    report_type: ExportReportType = Query(..., description="Dataset to export: files, transactions, or duplicates"),
    export_format: ExportFormat = Query("csv", description="Export format: csv or json"),
    max_rows: int = Query(DEFAULT_EXPORT_MAX_ROWS, ge=1, le=DEFAULT_EXPORT_MAX_ROWS, description="Maximum rows to export"),
    file_id: Optional[int] = Query(None, ge=1),
    filename: Optional[str] = Query(None),
    file_format: Optional[str] = Query(None),
    transaction_id: Optional[str] = Query(None),
    transaction_record_id: Optional[int] = Query(None, ge=1),
    sender_id: Optional[str] = Query(None),
    receiver_id: Optional[str] = Query(None),
    transaction_type: Optional[str] = Query(None),
    validation_status: Optional[str] = Query(None),
    error_code: Optional[str] = Query(None),
    duplicate_type: Optional[str] = Query(None),
    has_duplicates: Optional[bool] = Query(None),
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    db: Session = Depends(get_db),
) -> Response:
    result = report_service.export_report(
        db=db,
        report_type=report_type,
        export_format=export_format,
        max_rows=max_rows,
        file_id=file_id,
        filename=filename,
        file_format=file_format,
        transaction_id=transaction_id,
        transaction_record_id=transaction_record_id,
        sender_id=sender_id,
        receiver_id=receiver_id,
        transaction_type=transaction_type,
        validation_status=validation_status,
        error_code=error_code,
        duplicate_type=duplicate_type,
        has_duplicates=has_duplicates,
        start_date=start_date,
        end_date=end_date,
    )
    headers = {
        "Content-Disposition": f'attachment; filename="{result.filename}"',
        "X-Export-Row-Count": str(result.exported_count),
        "X-Export-Total-Matching": str(result.total_matching),
        "X-Export-Limit": str(result.export_limit),
        "X-Export-Truncated": "true" if result.limit_reached else "false",
    }
    if result.limit_reached:
        headers["X-Export-Notice"] = (
            f"Export reached limit of {result.export_limit} row(s); "
            f"{result.total_matching} total record(s) matched filters."
        )
    return Response(content=result.content, media_type=result.media_type, headers=headers)
