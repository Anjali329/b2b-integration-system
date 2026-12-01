"""
app/parsers/csv_parser.py
─────────────────────────
Dedicated CSV transaction parser using Python's built-in csv.DictReader.

Extracts normalized CommonTransaction instances from CSV files while preserving
exact 1-indexed row numbers, handling varying column headers, empty lines,
extra or missing column values, and data type conversions.
"""
import csv
import io
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Union

from app.parsers.base import BaseParser, ParsingResult
from app.schemas.transaction import CommonTransaction


class CSVParser(BaseParser):
    """Parses tabular CSV transaction documents into the common transaction structure."""

    def parse(
        self,
        file_path: Union[Path, str],
        content_bytes: Optional[bytes] = None,
    ) -> ParsingResult:
        result = ParsingResult(file_format="CSV")

        # 1. Read content
        try:
            raw_bytes = self.read_content_bytes(file_path, content_bytes)
        except Exception as exc:
            result.add_error(
                code="FILE_READ_ERROR",
                message=f"Failed to read CSV file: {exc}",
            )
            return result

        # 2. Check for empty file
        if not raw_bytes or not raw_bytes.strip():
            result.add_error(
                code="EMPTY_FILE",
                message="CSV file is empty (0 bytes or only whitespace).",
            )
            return result

        # 3. Decode text safely (UTF-8 with BOM handling)
        try:
            text_content = raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError:
            try:
                text_content = raw_bytes.decode("latin-1")
                result.add_warning(
                    code="ENCODING_FALLBACK",
                    message="CSV file was decoded using latin-1 encoding fallback.",
                    source_location="File",
                )
            except Exception as exc:
                result.add_error(
                    code="ENCODING_ERROR",
                    message=f"Failed to decode CSV content: {exc}",
                )
                return result

        # 4. Check for header line
        lines = [line for line in text_content.splitlines() if line.strip()]
        if not lines:
            result.add_error(
                code="EMPTY_FILE",
                message="CSV file contains no readable data rows.",
            )
            return result

        csv_file = io.StringIO(text_content)
        # Use csv.reader first to inspect raw headers for duplicate detection
        raw_reader = csv.reader(io.StringIO(text_content))
        try:
            raw_header_row = next(raw_reader, None)
        except Exception as exc:
            result.add_error(
                code="CSV_PARSE_ERROR",
                message=f"Error reading CSV header row: {exc}",
                source_location="Row 1",
            )
            return result

        if not raw_header_row or not any(h.strip() for h in raw_header_row):
            result.add_error(
                code="MISSING_HEADERS",
                message="CSV file does not contain valid column headers.",
                source_location="Row 1",
            )
            return result

        # Check duplicate headers
        seen_headers: Set[str] = set()
        for idx, h in enumerate(raw_header_row):
            clean_h = h.strip().lower()
            if not clean_h:
                continue
            if clean_h in seen_headers:
                result.add_warning(
                    code="DUPLICATE_HEADER",
                    message=f"Duplicate column header '{h.strip()}' detected at column {idx + 1}.",
                    source_location=f"Row 1, Column {idx + 1}",
                    field_name=h.strip(),
                )
            seen_headers.add(clean_h)

        # 5. Build DictReader and verify required columns
        dict_reader = csv.DictReader(
            (line for line in csv_file.getvalue().splitlines() if line.strip()),
            restkey="_extra_values",
            restval=None,
        )

        header_names = dict_reader.fieldnames or []
        header_map: Dict[str, str] = {}  # raw_header -> canonical_field
        for h in header_names:
            if h:
                canonical = self.map_field_key(h)
                if canonical:
                    header_map[h] = canonical

        # Check that transaction_id can be extracted
        if "transaction_id" not in header_map.values():
            result.add_error(
                code="MISSING_REQUIRED_COLUMNS",
                message=(
                    "CSV is missing required 'TransactionID' column. "
                    f"Found columns: {', '.join(h for h in header_names if h)}."
                ),
                source_location="Row 1",
                field_name="transaction_id",
            )
            return result

        # 6. Process rows (DictReader line_num starts at 2 for first data row)
        for row in dict_reader:
            row_idx = dict_reader.line_num
            loc_marker = f"Row {row_idx}"

            # Check for extra values in row
            extra_vals = row.get("_extra_values")
            if extra_vals:
                result.add_warning(
                    code="EXTRA_VALUES_IN_ROW",
                    message=f"Row contains {len(extra_vals)} unexpected extra value(s): {extra_vals}",
                    source_location=loc_marker,
                )

            # Map row fields to canonical attributes
            mapped_fields: Dict[str, Any] = {}
            raw_dict: Dict[str, Any] = {}

            for col_name, val in row.items():
                if col_name == "_extra_values":
                    continue
                clean_val = val.strip() if isinstance(val, str) else val
                raw_dict[col_name] = clean_val
                canonical = header_map.get(col_name)
                if canonical and clean_val is not None:
                    mapped_fields[canonical] = clean_val

            # Validate transaction_id
            tx_id = mapped_fields.get("transaction_id")
            if not tx_id:
                result.add_error(
                    code="MISSING_TRANSACTION_ID",
                    message=f"Missing required 'TransactionID' at {loc_marker}.",
                    source_location=loc_marker,
                    field_name="transaction_id",
                )
                continue

            # Parse quantity
            raw_qty = mapped_fields.get("quantity")
            parsed_qty, qty_err = self.parse_numeric_quantity(raw_qty, source_location=loc_marker)
            if qty_err:
                result.add_error(
                    code="INVALID_QUANTITY",
                    message=qty_err,
                    source_location=loc_marker,
                    field_name="quantity",
                )
                continue

            # Build CommonTransaction
            try:
                tx_record = CommonTransaction(
                    transaction_id=str(tx_id).strip(),
                    sender_id=str(mapped_fields["sender_id"]).strip() if mapped_fields.get("sender_id") else None,
                    receiver_id=str(mapped_fields["receiver_id"]).strip() if mapped_fields.get("receiver_id") else None,
                    transaction_date=str(mapped_fields["transaction_date"]).strip() if mapped_fields.get("transaction_date") else None,
                    product_id=str(mapped_fields["product_id"]).strip() if mapped_fields.get("product_id") else None,
                    quantity=parsed_qty,
                    status=str(mapped_fields.get("status", "ACTIVE")).strip() or "ACTIVE",
                    source_location=loc_marker,
                    raw_data=raw_dict,
                )
                result.transactions.append(tx_record)
            except Exception as exc:
                result.add_error(
                    code="TRANSACTION_CONSTRUCTION_ERROR",
                    message=f"Failed to construct transaction at {loc_marker}: {exc}",
                    source_location=loc_marker,
                )

        if not result.transactions and not result.errors:
            result.add_error(
                code="NO_TRANSACTIONS_FOUND",
                message="No data rows found in CSV document.",
                source_location="File",
            )

        return result
