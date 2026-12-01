"""
app/services/parser_service.py
──────────────────────────────
Service orchestrating transaction file parsing workflows.

Integrates with the PostgreSQL persistence layer to retrieve uploaded file metadata,
locates physical files on disk, selects the appropriate parser from the registry,
executes parsing into the common transaction structure, and returns a unified response.
"""
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestError, NotFoundError
from app.core.logging_config import get_logger
from app.models.uploaded_file import UploadedFile
from app.parsers.base import ParsingResult
from app.parsers.registry import parser_registry
from app.schemas.transaction import ParseFileResponse

logger = get_logger("app.services.parser_service")


class ParserService:
    """Orchestrates parsing of stored or in-memory transaction files."""

    def parse_file(self, db: Session, file_id: int) -> ParseFileResponse:
        """
        Parses an existing uploaded file identified by file_id.

        Steps:
          1. Queries uploaded_files table for metadata.
          2. Validates format support (rejects EDI/TXT in Phase 5).
          3. Verifies physical file existence on disk.
          4. Invokes the matching parser.
          5. Returns unified ParseFileResponse.
        """
        # 1. Retrieve metadata
        uploaded_file = db.get(UploadedFile, file_id)
        if not uploaded_file:
            raise NotFoundError(f"Uploaded file with ID {file_id} not found.")

        # 2. Locate physical file
        storage_path = Path(uploaded_file.storage_path)
        if not storage_path.exists():
            logger.error(
                f"Physical file missing for file ID {file_id} at {storage_path}"
            )
            raise NotFoundError(
                f"Stored file for ID {file_id} could not be found on server disk."
            )

        # 3. Select format parser
        file_format = (uploaded_file.file_format or "").strip().upper()
        if file_format == "TXT":
            sample_header = storage_path.read_bytes()[:128].lstrip()
            if sample_header.startswith(b"ISA"):
                parser = parser_registry.get_parser("EDI")
            else:
                raise BadRequestError(
                    f"File '{uploaded_file.original_filename}' (TXT) does not contain supported EDI content. "
                    "Only TXT files with valid ANSI X12 ISA interchange headers can be parsed as EDI."
                )
        else:
            parser = parser_registry.get_parser(file_format)

        # 4. Execute parsing
        logger.info(
            f"Parsing file ID {file_id} ('{uploaded_file.original_filename}', format: {uploaded_file.file_format})"
        )
        result: ParsingResult = parser.parse(file_path=storage_path)

        # 5. Build response
        response = ParseFileResponse(
            file_id=uploaded_file.id,
            file_format=uploaded_file.file_format,
            status=result.status,
            total_transactions=len(result.transactions),
            transactions=result.transactions,
            errors=result.errors,
            warnings=result.warnings,
        )

        logger.info(
            f"Completed parsing file ID {file_id}: status={response.status}, "
            f"transactions={response.total_transactions}, errors={len(response.errors)}"
        )
        return response

    def parse_content(
        self,
        content_bytes: bytes,
        file_format: str,
        filename: Optional[str] = None,
    ) -> ParsingResult:
        """Parses in-memory content directly (used for tests and direct validation)."""
        fmt = (file_format or "").strip().upper()
        if fmt == "TXT":
            if content_bytes.lstrip().startswith(b"ISA"):
                parser = parser_registry.get_parser("EDI")
            else:
                raise BadRequestError("TXT content does not contain supported EDI content (missing ISA header).")
        else:
            parser = parser_registry.get_parser(fmt)
        dummy_path = filename or f"memory.{file_format.lower()}"
        return parser.parse(file_path=dummy_path, content_bytes=content_bytes)


# Singleton instance
parser_service = ParserService()
