"""
app/services/system_service.py
──────────────────────────────
Business logic for system diagnostic and operational checks.
"""
from datetime import datetime, timezone
from app.schemas.system import DiagnosticPingRequest, DiagnosticPingResponse


class SystemService:
    """Service handling diagnostic and system maintenance logic."""

    @staticmethod
    def process_diagnostic_ping(payload: DiagnosticPingRequest) -> DiagnosticPingResponse:
        """Processes a diagnostic ping payload and computes server-side metadata."""
        now_utc = datetime.now(timezone.utc).isoformat() if payload.echo_timestamp else None
        return DiagnosticPingResponse(
            received_message=payload.message,
            transaction_type=payload.transaction_type,
            status="processed",
            server_time=now_utc,
        )


system_service = SystemService()
