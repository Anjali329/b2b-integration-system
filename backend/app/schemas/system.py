"""
app/schemas/system.py
─────────────────────
Pydantic schemas for system diagnostic, configuration, and validation test endpoints.
"""
from typing import Optional, Literal
from pydantic import BaseModel, Field


class DiagnosticPingRequest(BaseModel):
    """
    Sample request model to test request validation.
    Enforces minimum length, non-empty fields, and strict enum values.
    """
    message: str = Field(
        ...,
        min_length=3,
        max_length=200,
        description="A test message between 3 and 200 characters",
        examples=["Test message for transaction validation"],
    )
    transaction_type: Literal["EDI", "XML", "OTHER"] = Field(
        ...,
        description="Type of transaction to test ('EDI', 'XML', or 'OTHER')",
        examples=["EDI"],
    )
    echo_timestamp: Optional[bool] = Field(
        default=True,
        description="Whether to echo the server UTC timestamp in the response",
    )


class DiagnosticPingResponse(BaseModel):
    """Response returned by the diagnostic ping test endpoint."""
    received_message: str
    transaction_type: str
    status: str
    server_time: Optional[str] = None
