"""
app/parsers/base.py
───────────────────
Abstract Base Parser defining the contract for all format-specific parsers.
Provides shared field normalization, type conversion, and error collection helpers.
"""
from abc import ABC, abstractmethod
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from app.schemas.transaction import (
    CommonTransaction,
    ParsingErrorDetail,
    ParsingWarningDetail,
)

# Canonical field name mappings (lower-cased, punctuation-stripped)
FIELD_ALIASES = {
    "transaction_id": {
        "transactionid", "transaction_id", "txnid", "txn_id", "id", "transid", "trans_id", "transaction"
    },
    "sender_id": {
        "senderid", "sender_id", "sender", "from", "sendername", "partner_a", "supplier_id"
    },
    "receiver_id": {
        "receiverid", "receiver_id", "receiver", "to", "receivername", "partner_b", "customer_id"
    },
    "transaction_date": {
        "transactiondate", "transaction_date", "date", "txndate", "txn_date", "doc_date", "order_date"
    },
    "product_id": {
        "productid", "product_id", "product", "itemid", "item_id", "sku", "part_number", "part_no"
    },
    "quantity": {
        "quantity", "qty", "count", "units", "transaction_quantity"
    },
    "status": {
        "status", "state", "txn_status", "order_status", "status_code"
    },
}


class ParsingResult:
    """Internal container for parser outcomes before API serialization."""

    def __init__(self, file_format: str):
        self.file_format = file_format
        self.transactions: List[CommonTransaction] = []
        self.errors: List[ParsingErrorDetail] = []
        self.warnings: List[ParsingWarningDetail] = []

    @property
    def status(self) -> str:
        """Derives status based on transactions and errors."""
        if not self.transactions and self.errors:
            return "FAILED"
        if self.transactions and self.errors:
            return "PARTIAL"
        return "SUCCESS"

    def add_error(
        self,
        code: str,
        message: str,
        source_location: Optional[str] = None,
        field_name: Optional[str] = None,
    ) -> None:
        self.errors.append(
            ParsingErrorDetail(
                code=code,
                message=message,
                source_location=source_location,
                field_name=field_name,
            )
        )

    def add_warning(
        self,
        code: str,
        message: str,
        source_location: Optional[str] = None,
        field_name: Optional[str] = None,
    ) -> None:
        self.warnings.append(
            ParsingWarningDetail(
                code=code,
                message=message,
                source_location=source_location,
                field_name=field_name,
            )
        )


class BaseParser(ABC):
    """
    Abstract interface for all transaction parsers.
    Concrete implementations exist for XML, CSV, JSON, and Phase 6 EDI.
    """

    @abstractmethod
    def parse(
        self,
        file_path: Union[Path, str],
        content_bytes: Optional[bytes] = None,
    ) -> ParsingResult:
        """Parses the input file or byte content and returns a unified ParsingResult."""
        pass

    @staticmethod
    def read_content_bytes(
        file_path: Union[Path, str],
        content_bytes: Optional[bytes] = None,
    ) -> bytes:
        """Helper to read raw bytes from parameter or local file path."""
        if content_bytes is not None:
            return content_bytes
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"File not found on storage path: {path}")
        return path.read_bytes()

    @staticmethod
    def map_field_key(raw_key: str) -> Optional[str]:
        """
        Maps an arbitrary raw field/tag/column name to canonical transaction field name.
        Returns canonical name (e.g., 'transaction_id') or None if unmapped.
        """
        clean_key = raw_key.strip().lower().replace("-", "_").replace(" ", "_")
        for canonical, aliases in FIELD_ALIASES.items():
            if clean_key in aliases or clean_key == canonical:
                return canonical
        return None

    @staticmethod
    def parse_numeric_quantity(
        value: Any,
        source_location: Optional[str] = None,
    ) -> Tuple[Optional[Union[int, float]], Optional[str]]:
        """
        Attempts to parse quantity into int or float.
        Returns (parsed_number, error_message).
        """
        if value is None or value == "":
            return None, None
        if isinstance(value, (int, float)):
            return value, None
        val_str = str(value).strip()
        if not val_str:
            return None, None
        try:
            if "." in val_str:
                return float(val_str), None
            return int(val_str), None
        except ValueError:
            loc_str = f" at {source_location}" if source_location else ""
            return None, f"Invalid numeric quantity '{val_str}'{loc_str}. Expected integer or decimal."
