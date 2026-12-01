"""
app/api/routes/duplicates.py
────────────────────────────
API endpoints for querying persisted duplicate transaction records across files.
"""
from typing import Optional
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.schemas.duplicate import CrossFileDuplicatesResponse
from app.services.duplicate_service import duplicate_service

router = APIRouter(tags=["Duplicates"])


@router.get(
    "",
    response_model=CrossFileDuplicatesResponse,
    status_code=status.HTTP_200_OK,
    summary="List duplicate transaction records across files",
    description=(
        "Retrieves paginated duplicate transaction records detected within or across "
        "uploaded files, optionally filtered by duplicate_type (WITHIN_FILE, CROSS_FILE) "
        "or transaction_id."
    ),
)
def list_duplicates(
    duplicate_type: Optional[str] = Query(
        None,
        description="Filter by detection type: WITHIN_FILE or CROSS_FILE",
    ),
    transaction_id: Optional[str] = Query(
        None,
        description="Filter by original or duplicate transaction ID",
    ),
    skip: int = Query(0, ge=0, description="Number of records to skip"),
    limit: int = Query(50, ge=1, le=100, description="Maximum number of records to return"),
    db: Session = Depends(get_db),
) -> CrossFileDuplicatesResponse:
    """Endpoint to list duplicate transaction records across uploaded files."""
    return duplicate_service.list_cross_file_duplicates(
        db=db,
        duplicate_type=duplicate_type,
        transaction_id=transaction_id,
        skip=skip,
        limit=limit,
    )
