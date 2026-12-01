"""
app/parsers/xml_parser.py
─────────────────────────
Dedicated XML transaction parser using Python's built-in xml.etree.ElementTree.

Extracts normalized CommonTransaction instances from XML documents while
safely handling XML namespaces, variable tag casings, multiple transaction
records, and malformed syntax.
"""
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from app.parsers.base import BaseParser, ParsingResult
from app.schemas.transaction import CommonTransaction


class XMLParser(BaseParser):
    """Parses XML transaction documents into the common transaction structure."""

    TRANSACTION_RECORD_TAGS = {
        "transaction", "order", "record", "item", "row", "entry", "message", "claim"
    }

    @staticmethod
    def _strip_namespace(tag: str) -> str:
        """Removes Clark notation namespace URI '{http://...}Tag' from tag name."""
        if "}" in tag:
            return tag.split("}", 1)[1]
        return tag

    def _extract_dict_from_element(self, elem: ET.Element) -> Dict[str, str]:
        """Extracts text content of child elements and attributes into a flat dictionary."""
        data: Dict[str, str] = {}
        # 1. Attributes
        for k, v in elem.attrib.items():
            clean_k = self._strip_namespace(k)
            if v:
                data[clean_k] = str(v).strip()

        # 2. Child tags
        for child in elem:
            child_tag = self._strip_namespace(child.tag)
            text_val = (child.text or "").strip()
            if text_val:
                data[child_tag] = text_val
            # Also capture any child attributes if not already present
            for k, v in child.attrib.items():
                attr_k = f"{child_tag}_{self._strip_namespace(k)}"
                if v and attr_k not in data:
                    data[attr_k] = str(v).strip()
        return data

    def _find_transaction_elements(self, root: ET.Element) -> List[ET.Element]:
        """Discovers transaction elements anywhere in the root or direct children."""
        root_tag = self._strip_namespace(root.tag).lower()

        # Case 1: Root itself is an atomic transaction
        if root_tag in self.TRANSACTION_RECORD_TAGS:
            return [root]

        # Case 2: Direct children match recognized record tags
        matching_children = [
            child for child in root
            if self._strip_namespace(child.tag).lower() in self.TRANSACTION_RECORD_TAGS
        ]
        if matching_children:
            return matching_children

        # Case 3: If root is a plural container (e.g. Transactions, Orders), treat all children as records
        if len(root) > 0 and any(plural in root_tag for plural in ("transactions", "orders", "records", "items", "data", "rows")):
            return list(root)

        # Case 4: Deep search for elements matching transaction tag names
        for record_tag in self.TRANSACTION_RECORD_TAGS:
            found = [elem for elem in root.iter() if self._strip_namespace(elem.tag).lower() == record_tag and elem is not root]
            if found:
                return found

        # Fallback: If root has children with child elements, return root's children
        if len(root) > 0:
            return list(root)

        return []

    def parse(
        self,
        file_path: Union[Path, str],
        content_bytes: Optional[bytes] = None,
    ) -> ParsingResult:
        result = ParsingResult(file_format="XML")

        # 1. Read content
        try:
            raw_bytes = self.read_content_bytes(file_path, content_bytes)
        except Exception as exc:
            result.add_error(
                code="FILE_READ_ERROR",
                message=f"Failed to read XML file: {exc}",
            )
            return result

        # 2. Check for empty file
        if not raw_bytes or not raw_bytes.strip():
            result.add_error(
                code="EMPTY_FILE",
                message="XML file is empty (0 bytes or only whitespace).",
            )
            return result

        # 3. Parse XML document
        try:
            root = ET.fromstring(raw_bytes)
        except ET.ParseError as err:
            result.add_error(
                code="MALFORMED_XML",
                message=f"XML syntax error: {err}",
                source_location=f"Line {err.lineno}, Column {err.offset}" if hasattr(err, "lineno") and err.lineno else None,
            )
            return result
        except Exception as exc:
            result.add_error(
                code="MALFORMED_XML",
                message=f"Failed to parse XML document: {exc}",
            )
            return result

        # 4. Locate transaction elements
        tx_elements = self._find_transaction_elements(root)
        if not tx_elements:
            result.add_error(
                code="NO_TRANSACTIONS_FOUND",
                message="No transaction records found in XML document.",
                source_location="Root",
            )
            return result

        # 5. Extract and normalize each transaction record
        for index, elem in enumerate(tx_elements):
            loc_marker = f"Transaction[{index}]"
            tag_name = self._strip_namespace(elem.tag)
            raw_dict = self._extract_dict_from_element(elem)

            # Map fields to canonical transaction attributes
            mapped_fields: Dict[str, Any] = {}
            unmapped_fields: Dict[str, Any] = {}

            for raw_k, raw_v in raw_dict.items():
                canonical = self.map_field_key(raw_k)
                if canonical:
                    mapped_fields[canonical] = raw_v
                else:
                    unmapped_fields[raw_k] = raw_v

            # Validate transaction_id presence
            tx_id = mapped_fields.get("transaction_id")
            if not tx_id:
                result.add_error(
                    code="MISSING_TRANSACTION_ID",
                    message=f"Record at {loc_marker} (<{tag_name}>) is missing required 'TransactionID'.",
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

            # Build normalized CommonTransaction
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

        return result
