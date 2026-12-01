"""
app/api/routes/troubleshooting.py
─────────────────────────────────
API endpoints for Phase 9 Transaction Troubleshooting Engine:
  • GET /runs/{run_id}                    — Troubleshoot a specific validation run
  • GET /transactions/{transaction_id}    — Troubleshoot a persisted Transaction row
  • GET /rules                            — List supported deterministic troubleshooting rules
"""
from typing import Optional
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.schemas.troubleshooting import (
    FileTroubleshootingResponse,
    TransactionTroubleshootingResponse,
    TroubleshootingCatalogResponse,
)
from app.services.troubleshooting_service import troubleshooting_service

router = APIRouter(tags=["Troubleshooting"])


@router.get(
    "/rules",
    response_model=TroubleshootingCatalogResponse,
    status_code=status.HTTP_200_OK,
    summary="List supported troubleshooting rules",
    description="Returns all deterministic validation and duplicate troubleshooting rules in the catalog.",
)
def get_troubleshooting_rules() -> TroubleshootingCatalogResponse:
    """Lists all supported troubleshooting rules."""
    return troubleshooting_service.list_supported_rules()


@router.get(
    "/runs/{run_id}",
    response_model=FileTroubleshootingResponse,
    status_code=status.HTTP_200_OK,
    summary="Troubleshoot a validation run",
    description=(
        "Translates validation errors, warnings, and duplicate records from a validation run "
        "into plain-English explanations, possible causes, inspection checks, and corrective actions."
    ),
)
def troubleshoot_run(
    run_id: int,
    db: Session = Depends(get_db),
) -> FileTroubleshootingResponse:
    """Troubleshoots a specific ValidationRun by its database ID."""
    return troubleshooting_service.troubleshoot_validation_run(db=db, run_id=run_id)


@router.get(
    "/transactions/{transaction_record_id}",
    response_model=TransactionTroubleshootingResponse,
    status_code=status.HTTP_200_OK,
    summary="Troubleshoot a persisted transaction record",
    description=(
        "Retrieves human-readable troubleshooting guidance and duplicate context for a specific "
        "Transaction database row ID."
    ),
)
def troubleshoot_transaction(
    transaction_record_id: int,
    run_id: Optional[int] = Query(None, ge=1, description="Optional specific validation run ID"),
    db: Session = Depends(get_db),
) -> TransactionTroubleshootingResponse:
    """Troubleshoots a single persisted Transaction record by its database primary key."""
    return troubleshooting_service.troubleshoot_transaction(
        db=db,
        transaction_record_id=transaction_record_id,
        run_id=run_id,
    )
