"""
app/api/routes/history.py
─────────────────────────
Read-only API endpoints for Phase 10 Historical Records:
  • GET /files                               — Paginated & filtered file processing history
  • GET /transactions                        — Paginated & filtered transaction history
  • GET /transactions/{transaction_record_id}— Single transaction detail with errors & duplicates
  • GET /duplicates                          — Paginated & filtered duplicate transaction history
"""
from typing import Optional
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.schemas.reports import (
    DuplicateHistoryResponse,
    FileHistoryResponse,
    TransactionHistoryDetailResponse,
    TransactionHistoryResponse,
)
from app.services.history_service import (
    DupSortField,
    FileSortField,
    SortOrder,
    TxDateFilterField,
    TxSortField,
    history_service,
)

router = APIRouter(tags=["History"])


@router.get(
    "/files",
    response_model=FileHistoryResponse,
    status_code=status.HTTP_200_OK,
    summary="List file processing history",
    description=(
        "Retrieves historical metadata for uploaded files alongside transaction counts, "
        "latest validation summary (preserving historical runs), and duplicate counts."
    ),
)
def get_file_history(
    file_id: Optional[int] = Query(None, ge=1, description="Filter by uploaded file ID"),
    filename: Optional[str] = Query(None, description="Case-insensitive substring match on filename"),
    file_format: Optional[str] = Query(None, description="Filter by format (XML, CSV, JSON, EDI, TXT)"),
    validation_status: Optional[str] = Query(
        None,
        description="Filter by latest validation status (PASSED, FAILED, WARNINGS, NOT_VALIDATED)",
    ),
    has_duplicates: Optional[bool] = Query(None, description="Filter files with/without duplicate records"),
    start_date: Optional[str] = Query(None, description="Inclusive UTC start date/datetime (YYYY-MM-DD or ISO)"),
    end_date: Optional[str] = Query(None, description="Inclusive UTC end date/datetime (YYYY-MM-DD or ISO)"),
    sort_by: FileSortField = Query("created_at", description="Sort field"),
    sort_order: SortOrder = Query("desc", description="Sort order: asc or desc"),
    page: int = Query(1, ge=1, description="Page number (1-indexed)"),
    page_size: int = Query(20, ge=1, le=100, description="Items per page (max 100)"),
    db: Session = Depends(get_db),
) -> FileHistoryResponse:
    return history_service.get_file_history(
        db=db,
        file_id=file_id,
        filename=filename,
        file_format=file_format,
        validation_status=validation_status,
        has_duplicates=has_duplicates,
        start_date=start_date,
        end_date=end_date,
        sort_by=sort_by,
        sort_order=sort_order,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/transactions",
    response_model=TransactionHistoryResponse,
    status_code=status.HTTP_200_OK,
    summary="Search and list transaction history",
    description=(
        "Retrieves persisted historical transactions preserving partner-scoped identity "
        "(sender_id, receiver_id, transaction_id) with multi-field filtering, sorting, and pagination."
    ),
)
def get_transaction_history(
    file_id: Optional[int] = Query(None, ge=1, description="Filter by uploaded file ID"),
    filename: Optional[str] = Query(None, description="Substring match on source filename"),
    transaction_id: Optional[str] = Query(None, description="Case/whitespace-normalized business transaction ID"),
    transaction_record_id: Optional[int] = Query(None, ge=1, description="Filter by Transaction DB primary key"),
    sender_id: Optional[str] = Query(None, description="Filter by sender partner ID"),
    receiver_id: Optional[str] = Query(None, description="Filter by receiver partner ID"),
    transaction_type: Optional[str] = Query(None, description="Filter by transaction type (e.g. 850, XML, CSV, JSON)"),
    file_format: Optional[str] = Query(None, description="Filter by source file format"),
    validation_status: Optional[str] = Query(None, description="Filter by validation status (VALID, INVALID, WARNING, PENDING)"),
    error_code: Optional[str] = Query(None, description="Filter by validation error/warning code"),
    duplicate_type: Optional[str] = Query(None, description="Filter by duplicate type (WITHIN_FILE, CROSS_FILE)"),
    start_date: Optional[str] = Query(None, description="Inclusive UTC start date/datetime"),
    end_date: Optional[str] = Query(None, description="Inclusive UTC end date/datetime"),
    date_field: TxDateFilterField = Query("created_at", description="Timestamp field for date range: created_at or transaction_date"),
    sort_by: TxSortField = Query("created_at", description="Sort field"),
    sort_order: SortOrder = Query("desc", description="Sort order: asc or desc"),
    page: int = Query(1, ge=1, description="Page number (1-indexed)"),
    page_size: int = Query(20, ge=1, le=100, description="Items per page (max 100)"),
    db: Session = Depends(get_db),
) -> TransactionHistoryResponse:
    return history_service.get_transaction_history(
        db=db,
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
        page=page,
        page_size=page_size,
    )


@router.get(
    "/transactions/{transaction_record_id}",
    response_model=TransactionHistoryDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Get historical details for one transaction record",
    description="Retrieves full historical context, validation issues, and duplicate records for one Transaction ID.",
)
def get_transaction_detail(
    transaction_record_id: int,
    db: Session = Depends(get_db),
) -> TransactionHistoryDetailResponse:
    return history_service.get_transaction_detail(
        db=db,
        transaction_record_id=transaction_record_id,
    )


@router.get(
    "/duplicates",
    response_model=DuplicateHistoryResponse,
    status_code=status.HTTP_200_OK,
    summary="List duplicate transaction history",
    description=(
        "Retrieves persisted WITHIN_FILE and CROSS_FILE duplicate history. Filtering by file_id "
        "returns duplicates where the file was either the original or the duplicate source."
    ),
)
def get_duplicate_history(
    file_id: Optional[int] = Query(None, ge=1, description="Filter by original or duplicate file ID"),
    transaction_id: Optional[str] = Query(None, description="Filter by original or duplicate business transaction ID"),
    sender_id: Optional[str] = Query(None, description="Filter by sender partner ID"),
    receiver_id: Optional[str] = Query(None, description="Filter by receiver partner ID"),
    duplicate_type: Optional[str] = Query(None, description="Filter by WITHIN_FILE or CROSS_FILE"),
    start_date: Optional[str] = Query(None, description="Inclusive UTC start date/datetime"),
    end_date: Optional[str] = Query(None, description="Inclusive UTC end date/datetime"),
    sort_by: DupSortField = Query("detected_at", description="Sort field"),
    sort_order: SortOrder = Query("desc", description="Sort order: asc or desc"),
    page: int = Query(1, ge=1, description="Page number (1-indexed)"),
    page_size: int = Query(20, ge=1, le=100, description="Items per page (max 100)"),
    db: Session = Depends(get_db),
) -> DuplicateHistoryResponse:
    return history_service.get_duplicate_history(
        db=db,
        file_id=file_id,
        transaction_id=transaction_id,
        sender_id=sender_id,
        receiver_id=receiver_id,
        duplicate_type=duplicate_type,
        start_date=start_date,
        end_date=end_date,
        sort_by=sort_by,
        sort_order=sort_order,
        page=page,
        page_size=page_size,
    )
