"""
tests/test_config.py
────────────────────
Unit tests for configuration loading, CORS origin parsing, and log security filters.
"""
import logging
from app.core.config import Settings
from app.core.logging_config import SensitiveDataFilter


def test_cors_origins_parsing_comma_separated():
    """Verify comma-separated string in ALLOWED_ORIGINS is parsed into a list."""
    s = Settings(ALLOWED_ORIGINS="http://localhost:5173,http://127.0.0.1:5173")
    assert isinstance(s.ALLOWED_ORIGINS, list)
    assert len(s.ALLOWED_ORIGINS) == 2
    assert "http://localhost:5173" in s.ALLOWED_ORIGINS
    assert "http://127.0.0.1:5173" in s.ALLOWED_ORIGINS


def test_cors_origins_list_preserved():
    """Verify list of origins is preserved as-is."""
    origins = ["http://localhost:3000", "http://localhost:5173"]
    s = Settings(ALLOWED_ORIGINS=origins)
    assert s.ALLOWED_ORIGINS == origins


def test_sensitive_data_filter_redaction():
    """Verify passwords, tokens, and secrets are redacted from log messages."""
    filter_instance = SensitiveDataFilter()
    record = logging.LogRecord(
        name="test",
        level=logging.INFO,
        pathname="",
        lineno=0,
        msg="Connecting to db with password='super_secret_password' and token=abc123xyz",
        args=(),
        exc_info=None,
    )
    filter_instance.filter(record)
    assert "super_secret_password" not in record.msg
    assert "abc123xyz" not in record.msg
    assert "REDACTED" in record.msg
