"""
app/services/file_service.py
────────────────────────────
Business logic for file ingestion, validation, streaming storage,
SHA-256 calculation, duplicate detection, and database persistence.
"""
import hashlib
import os
import uuid
from pathlib import Path
from typing import List, Tuple

from fastapi import UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import (
    AppException,
    BadRequestError,
    ConflictError,
    FileTooLargeError,
    NotFoundError,
)
from app.core.logging_config import get_logger
from app.models.uploaded_file import UploadedFile

logger = get_logger("app.services.file_service")

# Mapping of file extensions to standard format identifiers
FORMAT_MAPPING = {
    ".xml": "XML",
    ".csv": "CSV",
    ".json": "JSON",
    ".edi": "EDI",
    ".txt": "TXT",
}

# Stream chunk size (64 KB) to avoid loading entire files into memory
CHUNK_SIZE = 64 * 1024


class FileService:
    """Encapsulates file upload, content inspection, storage, and retrieval workflows."""

    def _get_upload_dir(self) -> Path:
        """Resolves and ensures the existence of the file upload directory."""
        upload_path = Path(settings.UPLOAD_DIR)
        if not upload_path.is_absolute():
            # Base relative paths on backend root directory
            backend_root = Path(__file__).resolve().parent.parent.parent
            upload_path = backend_root / settings.UPLOAD_DIR
        upload_path.mkdir(parents=True, exist_ok=True)
        return upload_path

    def _validate_basic_content(self, ext: str, sample_bytes: bytes) -> None:
        """
        Performs non-invasive sanity checks on the first chunk of uploaded data.
        Verifies that file contents correspond to textual format markers without
        triggering heavy XML/EDI schema or transaction parsing (reserved for Phase 5).
        """
        # 1. Reject binary executables or null bytes
        if b"\x00" in sample_bytes[:1024]:
            raise BadRequestError("File appears to be binary or corrupted.")

        try:
            sample_text = sample_bytes.decode("utf-8", errors="replace").strip()
        except Exception as exc:
            raise BadRequestError(f"File could not be decoded as text: {exc}")

        if not sample_text:
            raise BadRequestError("File contains no readable text content.")

        # 2. Format-specific marker sanity checks
        if ext == ".xml":
            if not sample_text.startswith("<"):
                raise BadRequestError("Invalid XML content: text must start with '<' or '<?xml'.")
        elif ext == ".json":
            if not (sample_text.startswith("{") or sample_text.startswith("[")):
                raise BadRequestError("Invalid JSON content: text must start with '{' or '['.")
        elif ext == ".edi":
            # Typical EDI X12 / EDIFACT markers (ISA, GS, ST, UNA, UNB) or delimiter-heavy text
            is_edi_header = any(
                sample_text.upper().startswith(prefix)
                for prefix in ("ISA", "UNA", "UNB", "ST", "BGM")
            )
            has_edi_delimiters = "*" in sample_text or "~" in sample_text or ":" in sample_text
            if not (is_edi_header or has_edi_delimiters):
                raise BadRequestError(
                    "Invalid EDI content: standard segment markers or delimiters not found."
                )
        elif ext in (".csv", ".txt"):
            # Ensure text is not completely whitespace
            if not sample_text:
                raise BadRequestError(f"Invalid {ext.upper()} content: empty or unreadable.")

    async def save_and_process_upload(
        self,
        file: UploadFile,
        db: Session,
    ) -> UploadedFile:
        """
        Receives an uploaded file stream, validates format & size, writes chunks
        to disk, computes SHA-256 fingerprint, performs duplicate checks against
        PostgreSQL, and registers the file in the database.
        """
        # ── 1. Validate filename and extension ────────────────────────────────
        raw_name = file.filename or ""
        original_filename = Path(raw_name).name.strip()
        if not original_filename:
            raise BadRequestError("A valid filename is required for file upload.")

        ext = Path(original_filename).suffix.lower()
        allowed = (
            settings.ALLOWED_EXTENSIONS
            if isinstance(settings.ALLOWED_EXTENSIONS, list)
            else [e.strip().lower() for e in str(settings.ALLOWED_EXTENSIONS).split(",")]
        )
        if not ext or ext not in allowed:
            allowed_str = ", ".join(allowed)
            raise BadRequestError(
                f"Unsupported file format '{ext or 'unknown'}'. Allowed formats: {allowed_str}."
            )

        format_label = FORMAT_MAPPING.get(ext, ext.replace(".", "").upper())

        # ── 2. Prepare safe destination path ──────────────────────────────────
        upload_dir = self._get_upload_dir()
        stored_filename = f"{uuid.uuid4().hex}{ext}"
        target_path = upload_dir / stored_filename

        max_size_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
        total_bytes = 0
        hasher = hashlib.sha256()
        first_chunk = b""

        # ── 3. Stream chunks to disk while calculating SHA-256 ────────────────
        try:
            with open(target_path, "wb") as f_out:
                while True:
                    chunk = await file.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    if not first_chunk:
                        first_chunk = chunk
                    total_bytes += len(chunk)

                    if total_bytes > max_size_bytes:
                        f_out.close()
                        if target_path.exists():
                            target_path.unlink(missing_ok=True)
                        raise FileTooLargeError(
                            f"File size exceeds maximum permitted limit of {settings.MAX_UPLOAD_SIZE_MB} MB."
                        )

                    hasher.update(chunk)
                    f_out.write(chunk)
        except Exception:
            if target_path.exists():
                target_path.unlink(missing_ok=True)
            raise

        # ── 4. Reject empty files ─────────────────────────────────────────────
        if total_bytes == 0:
            if target_path.exists():
                target_path.unlink(missing_ok=True)
            raise BadRequestError("Uploaded file is empty (0 bytes).")

        # ── 5. Basic content sanity check ─────────────────────────────────────
        try:
            self._validate_basic_content(ext, first_chunk)
        except Exception:
            if target_path.exists():
                target_path.unlink(missing_ok=True)
            raise

        # ── 6. Duplicate SHA-256 detection ────────────────────────────────────
        file_hash = hasher.hexdigest()
        existing = db.execute(
            select(UploadedFile).where(UploadedFile.file_hash == file_hash)
        ).scalar_one_or_none()

        if existing:
            # Duplicate found! Purge written file and abort
            if target_path.exists():
                target_path.unlink(missing_ok=True)
            logger.warning(
                f"Duplicate upload rejected: '{original_filename}' matches existing "
                f"record ID {existing.id} (SHA-256: {file_hash[:12]}...)"
            )
            raise ConflictError(
                f"Duplicate file detected. An identical file '{existing.original_filename}' "
                f"(ID: {existing.id}) has already been uploaded."
            )

        # ── 7. Persist file metadata in PostgreSQL ────────────────────────────
        db_file = UploadedFile(
            original_filename=original_filename,
            stored_filename=stored_filename,
            file_hash=file_hash,
            file_format=format_label,
            file_size=total_bytes,
            storage_path=str(target_path.resolve()),
            upload_status="STORED",
        )

        try:
            db.add(db_file)
            db.commit()
            db.refresh(db_file)
            logger.info(
                f"Successfully uploaded and persisted file ID {db_file.id}: "
                f"'{original_filename}' -> '{stored_filename}' ({total_bytes} bytes, {format_label})"
            )
        except Exception as exc:
            db.rollback()
            if target_path.exists():
                target_path.unlink(missing_ok=True)
            logger.exception(f"Database commit failed during file persistence: {exc}")
            raise AppException(
                message="Database error occurred while persisting file metadata.",
                status_code=500,
                error_code="DATABASE_ERROR",
            )

        return db_file

    def get_file_by_id(self, db: Session, file_id: int) -> UploadedFile:
        """Retrieves metadata for a specific uploaded file by ID."""
        stmt = select(UploadedFile).where(UploadedFile.id == file_id)
        record = db.execute(stmt).scalar_one_or_none()
        if not record:
            raise NotFoundError(f"Uploaded file with ID {file_id} not found.")
        return record

    def list_files(
        self,
        db: Session,
        skip: int = 0,
        limit: int = 50,
    ) -> Tuple[List[UploadedFile], int]:
        """Returns paginated uploaded files ordered newest first."""
        total = db.scalar(select(func.count(UploadedFile.id))) or 0
        stmt = (
            select(UploadedFile)
            .order_by(UploadedFile.created_at.desc())
            .offset(skip)
            .limit(limit)
        )
        items = list(db.execute(stmt).scalars().all())
        return items, total


# Singleton instance
file_service = FileService()
