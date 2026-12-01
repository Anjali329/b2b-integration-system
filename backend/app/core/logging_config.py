"""
app/core/logging_config.py
──────────────────────────
Centralized logging configuration for the FastAPI application.

Design highlights:
  • Structured, readable format with timestamp, level, module name, and message.
  • Sensitive data sanitizer: Masks keywords like 'password', 'secret', 'token',
    and 'authorization' to prevent accidental exposure in log outputs.
  • Configurable log level from environment variables.
"""
import logging
import re
import sys
from typing import Optional


# Regex pattern to match common sensitive key-value pairs (e.g., password=XYZ, "secret": "ABC")
SENSITIVE_PATTERN = re.compile(
    r'(?i)(password|secret|token|api_key|authorization|bearer)\s*[:=]\s*["\']?([^"\'\s,;]+)["\']?'
)


class SensitiveDataFilter(logging.Filter):
    """
    Log filter that masks sensitive values (passwords, tokens, API keys)
    before they are written to console or file outputs.
    """
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = SENSITIVE_PATTERN.sub(r'\1=***REDACTED***', record.msg)
        return True


def setup_logging(log_level: Optional[str] = "INFO") -> None:
    """
    Configures root and application loggers.
    Safe to call once during application bootstrap.
    """
    numeric_level = getattr(logging, (log_level or "INFO").upper(), logging.INFO)

    log_format = (
        "[%(asctime)s] [%(levelname)s] [%(name)s:%(lineno)d] - %(message)s"
    )
    date_format = "%Y-%m-%d %H:%M:%S"

    # Configure stdout stream handler with filter
    handler = logging.StreamHandler(sys.stdout)
    handler.setLevel(numeric_level)
    handler.setFormatter(logging.Formatter(fmt=log_format, datefmt=date_format))
    handler.addFilter(SensitiveDataFilter())

    root_logger = logging.getLogger()
    root_logger.setLevel(numeric_level)

    # Avoid duplicate handlers if setup_logging is called multiple times (e.g. in tests)
    if not any(isinstance(h, logging.StreamHandler) for h in root_logger.handlers):
        root_logger.addHandler(handler)
    else:
        # Update existing handler
        for h in root_logger.handlers:
            h.setLevel(numeric_level)
            h.setFormatter(logging.Formatter(fmt=log_format, datefmt=date_format))
            h.addFilter(SensitiveDataFilter())

    # Quiet overly chatty third-party loggers
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    """Convenience helper to obtain a named logger."""
    return logging.getLogger(name)
