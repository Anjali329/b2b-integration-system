"""
app/schemas/file.py
───────────────────
Pydantic schemas for file upload, metadata retrieval, and listing.
"""
from datetime import datetime
from typing import List
from pydantic import BaseModel, ConfigDict, Field


class FileMetadataResponse(BaseModel):
    """Safe metadata representation of an uploaded file (no internal disk paths)."""
    id: int = Field(..., description="Unique database identifier for the file")
    original_filename: str = Field(..., description="Original client-supplied filename")
    stored_filename: str = Field(..., description="Safe UUID-based filename on disk")
    file_format: str = Field(..., description="Detected file format (XML, CSV, JSON, EDI, TXT)")
    file_size: int = Field(..., description="File size in bytes")
    file_hash: str = Field(..., description="SHA-256 cryptographic checksum")
    upload_status: str = Field(..., description="File status (e.g. STORED, PENDING, FAILED)")
    created_at: datetime = Field(..., description="UTC timestamp of file upload")

    model_config = ConfigDict(from_attributes=True)


class FileUploadResponse(BaseModel):
    """Response returned upon successful file upload."""
    success: bool = Field(True, description="Indicates operation success")
    message: str = Field(..., description="Confirmation message")
    file: FileMetadataResponse = Field(..., description="Uploaded file metadata")


class FileListResponse(BaseModel):
    """Response returned when querying file history."""
    items: List[FileMetadataResponse] = Field(..., description="List of uploaded files")
    total: int = Field(..., description="Total number of uploaded files matching query")
