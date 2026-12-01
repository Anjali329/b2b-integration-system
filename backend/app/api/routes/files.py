"""
app/api/routes/files.py
───────────────────────
API endpoints for file uploads, metadata retrieval, and uploaded file history.
"""
from typing import List, Optional
from fastapi import APIRouter, Depends, File, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.schemas.duplicate import FileDuplicateReportResponse
from app.schemas.file import (
    FileListResponse,
    FileMetadataResponse,
    FileUploadResponse,
)
from app.schemas.transaction import ParseFileResponse
from app.schemas.troubleshooting import FileTroubleshootingResponse
from app.schemas.validation import (
    FileValidationHistoryResponse,
    FileValidationResponse,
)
from app.services.duplicate_service import duplicate_service
from app.services.file_service import file_service
from app.services.parser_service import parser_service
from app.services.troubleshooting_service import troubleshooting_service
from app.services.validation_service import validation_service

router = APIRouter(tags=["Files"])


@router.post(
    "/upload",
    response_model=FileUploadResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload a transaction file",
    description=(
        "Uploads an EDI, XML, CSV, JSON, or TXT transaction file via multipart/form-data. "
        "Validates format, checks file size, stores the file securely using a UUID filename, "
        "calculates its SHA-256 hash, and detects duplicate uploads."
    ),
)
async def upload_file(
    file: UploadFile = File(..., description="File to upload (.xml, .csv, .json, .edi, .txt)"),
    db: Session = Depends(get_db),
) -> FileUploadResponse:
    """Endpoint for uploading transaction files."""
    db_file = await file_service.save_and_process_upload(file=file, db=db)
    return FileUploadResponse(
        success=True,
        message="File uploaded and stored successfully.",
        file=FileMetadataResponse.model_validate(db_file),
    )


@router.get(
    "",
    response_model=FileListResponse,
    summary="List uploaded files",
    description="Retrieves a paginated list of previously uploaded transaction files.",
)
def list_files(
    skip: int = Query(0, ge=0, description="Number of records to skip"),
    limit: int = Query(50, ge=1, le=100, description="Max number of records to return"),
    db: Session = Depends(get_db),
) -> FileListResponse:
    """Endpoint to list all uploaded files with pagination."""
    items, total = file_service.list_files(db=db, skip=skip, limit=limit)
    return FileListResponse(
        items=[FileMetadataResponse.model_validate(item) for item in items],
        total=total,
    )


@router.get(
    "/{file_id}",
    response_model=FileMetadataResponse,
    summary="Get file metadata by ID",
    description="Retrieves metadata for a specific uploaded file by its database ID.",
)
def get_file(
    file_id: int,
    db: Session = Depends(get_db),
) -> FileMetadataResponse:
    """Endpoint to retrieve a specific uploaded file record."""
    record = file_service.get_file_by_id(db=db, file_id=file_id)
    return FileMetadataResponse.model_validate(record)


@router.post(
    "/{file_id}/parse",
    response_model=ParseFileResponse,
    status_code=status.HTTP_200_OK,
    summary="Parse an uploaded transaction file",
    description=(
        "Parses an already-uploaded XML, CSV, or JSON transaction file by file ID, "
        "extracts transaction records, and normalizes them into the common transaction structure. "
        "Returns normalized transactions, parsing errors, and warnings."
    ),
)
def parse_file(
    file_id: int,
    db: Session = Depends(get_db),
) -> ParseFileResponse:
    """Endpoint to trigger parsing on an uploaded file."""
    return parser_service.parse_file(db=db, file_id=file_id)


@router.post(
    "/{file_id}/validate",
    response_model=FileValidationResponse,
    status_code=status.HTTP_200_OK,
    summary="Validate transactions in an uploaded file",
    description=(
        "Parses an uploaded XML, CSV, JSON, or ANSI X12 EDI 850 file, runs business "
        "validation rules against each extracted CommonTransaction, persists an immutable "
        "ValidationRun and ValidationError records, and returns structured results."
    ),
)
def validate_file(
    file_id: int,
    db: Session = Depends(get_db),
) -> FileValidationResponse:
    """Endpoint to trigger parsing and business validation on an uploaded file."""
    return validation_service.validate_file(db=db, file_id=file_id)


@router.get(
    "/{file_id}/validations",
    response_model=FileValidationHistoryResponse,
    status_code=status.HTTP_200_OK,
    summary="Get validation run history for a file",
    description="Retrieves all historical validation runs and persisted issues for an uploaded file.",
)
def get_file_validations(
    file_id: int,
    db: Session = Depends(get_db),
) -> FileValidationHistoryResponse:
    """Endpoint to retrieve validation history for an uploaded file."""
    return validation_service.get_file_validation_history(db=db, file_id=file_id)


@router.get(
    "/{file_id}/duplicates",
    response_model=FileDuplicateReportResponse,
    status_code=status.HTTP_200_OK,
    summary="Get duplicate transaction report for a file",
    description=(
        "Retrieves duplicate detection summary counts and persisted duplicate traceability "
        "records associated with an uploaded file."
    ),
)
def get_file_duplicates(
    file_id: int,
    db: Session = Depends(get_db),
) -> FileDuplicateReportResponse:
    """Endpoint to retrieve duplicate transaction records for an uploaded file."""
    return duplicate_service.get_file_duplicates(db=db, file_id=file_id)


@router.get(
    "/{file_id}/troubleshoot",
    response_model=FileTroubleshootingResponse,
    status_code=status.HTTP_200_OK,
    summary="Get troubleshooting guidance for a file",
    description=(
        "Generates human-readable explanations, possible causes, inspection checks, "
        "and corrective actions for validation errors, warnings, and duplicate findings "
        "associated with an uploaded file."
    ),
)
def troubleshoot_file(
    file_id: int,
    run_id: Optional[int] = Query(None, ge=1, description="Optional specific validation run ID"),
    db: Session = Depends(get_db),
) -> FileTroubleshootingResponse:
    """Endpoint to retrieve troubleshooting guidance for an uploaded file."""
    return troubleshooting_service.troubleshoot_file(db=db, file_id=file_id, run_id=run_id)
