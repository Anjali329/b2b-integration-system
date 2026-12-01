"""
app/parsers/json_parser.py
──────────────────────────
Dedicated JSON transaction parser using Python's built-in json module.

Extracts normalized CommonTransaction instances from JSON structures:
  • Single transaction object: { "transaction_id": ... }
  • Array of transaction objects: [ { "transaction_id": ... }, ... ]
  • Enveloped transaction collection: { "transactions": [ ... ] } or { "data": [ ... ] }
"""
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from app.parsers.base import BaseParser, ParsingResult
from app.schemas.transaction import CommonTransaction


class JSONParser(BaseParser):
    """Parses JSON transaction documents into the common transaction structure."""

    COLLECTION_KEYS = {"transactions", "records", "data", "items", "orders", "entries"}

    def _extract_items(self, parsed_json: Any) -> Tuple[List[Dict[str, Any]], Optional[str]]:
        """
        Normalizes the parsed JSON into a list of raw transaction dictionaries.
        Returns (items_list, error_code_if_unsupported).
        """
        # Case 1: Root is a list of objects
        if isinstance(parsed_json, list):
            items = []
            for elem in parsed_json:
                if isinstance(elem, dict):
                    items.append(elem)
                else:
                    return [], "INVALID_ARRAY_ELEMENTS"
            return items, None

        # Case 2: Root is a dictionary
        if isinstance(parsed_json, dict):
            # Check if root itself is an atomic transaction
            mapped_keys = {self.map_field_key(k) for k in parsed_json.keys()}
            if "transaction_id" in mapped_keys:
                return [parsed_json], None

            # Check if root contains a collection key
            for key in self.COLLECTION_KEYS:
                if key in parsed_json:
                    val = parsed_json[key]
                    if isinstance(val, list):
                        items = [elem for elem in val if isinstance(elem, dict)]
                        return items, None
                    elif isinstance(val, dict):
                        return [val], None
                    else:
                        return [], "INVALID_COLLECTION_TYPE"

            # Check for case-insensitive match for collection keys
            for k, val in parsed_json.items():
                if k.lower() in self.COLLECTION_KEYS:
                    if isinstance(val, list):
                        items = [elem for elem in val if isinstance(elem, dict)]
                        return items, None
                    elif isinstance(val, dict):
                        return [val], None

            return [], "NO_TRANSACTIONS_FOUND"

        # Case 3: Root is primitive (int, str, bool, etc.)
        return [], "UNSUPPORTED_STRUCTURE"

    def parse(
        self,
        file_path: Union[Path, str],
        content_bytes: Optional[bytes] = None,
    ) -> ParsingResult:
        result = ParsingResult(file_format="JSON")

        # 1. Read content
        try:
            raw_bytes = self.read_content_bytes(file_path, content_bytes)
        except Exception as exc:
            result.add_error(
                code="FILE_READ_ERROR",
                message=f"Failed to read JSON file: {exc}",
            )
            return result

        # 2. Check for empty file
        if not raw_bytes or not raw_bytes.strip():
            result.add_error(
                code="EMPTY_FILE",
                message="JSON file is empty (0 bytes or only whitespace).",
            )
            return result

        # 3. Parse JSON document
        try:
            parsed_json = json.loads(raw_bytes.decode("utf-8-sig"))
        except json.JSONDecodeError as err:
            result.add_error(
                code="MALFORMED_JSON",
                message=f"JSON syntax error: {err.msg}",
                source_location=f"Line {err.lineno}, Column {err.colno}",
            )
            return result
        except UnicodeDecodeError as err:
            result.add_error(
                code="ENCODING_ERROR",
                message=f"Failed to decode JSON content as UTF-8: {err}",
            )
            return result
        except Exception as exc:
            result.add_error(
                code="MALFORMED_JSON",
                message=f"Failed to parse JSON content: {exc}",
            )
            return result

        # 4. Extract raw transaction dictionaries
        raw_items, extraction_error = self._extract_items(parsed_json)
        if extraction_error == "UNSUPPORTED_STRUCTURE":
            result.add_error(
                code="UNSUPPORTED_STRUCTURE",
                message="Root JSON value must be an object or array of objects, not a primitive value.",
                source_location="Root",
            )
            return result
        elif extraction_error == "INVALID_ARRAY_ELEMENTS":
            result.add_error(
                code="INVALID_STRUCTURE",
                message="JSON root array must contain transaction objects, not primitive values.",
                source_location="Root",
            )
            return result
        elif extraction_error == "INVALID_COLLECTION_TYPE":
            result.add_error(
                code="INVALID_STRUCTURE",
                message="The transactions collection field in JSON must contain an array of objects.",
                source_location="Root",
            )
            return result
        elif extraction_error == "NO_TRANSACTIONS_FOUND" or not raw_items:
            result.add_error(
                code="NO_TRANSACTIONS_FOUND",
                message="No transaction records or recognizable collection found in JSON document.",
                source_location="Root",
            )
            return result

        # 5. Extract and normalize each transaction record
        for index, item_dict in enumerate(raw_items):
            loc_marker = f"Transaction[{index}]"

            mapped_fields: Dict[str, Any] = {}
            for raw_k, raw_v in item_dict.items():
                canonical = self.map_field_key(raw_k)
                if canonical:
                    mapped_fields[canonical] = raw_v

            # Validate transaction_id
            tx_id = mapped_fields.get("transaction_id")
            if not tx_id:
                result.add_error(
                    code="MISSING_TRANSACTION_ID",
                    message=f"Record at {loc_marker} is missing required 'transaction_id'.",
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
                    raw_data=item_dict,
                )
                result.transactions.append(tx_record)
            except Exception as exc:
                result.add_error(
                    code="TRANSACTION_CONSTRUCTION_ERROR",
                    message=f"Failed to construct transaction at {loc_marker}: {exc}",
                    source_location=loc_marker,
                )

        return result
