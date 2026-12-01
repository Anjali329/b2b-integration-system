"""
app/parsers/edi_parser.py
─────────────────────────
Lightweight ANSI X12 EDI parser specializing in 850 Purchase Order transactions.

Capabilities:
  • Delimiter detection: dynamically detects element separator, component separator,
    and segment terminator from the fixed-width ISA interchange header.
  • Structural validation: validates presence and order of required segments
    (ISA, GS, ST, BEG, PO1, SE, GE, IEA).
  • Control number verification: verifies ISA13 == IEA02, GS06 == GE02, ST02 == SE02.
  • Trailer count validation: checks SE01 segment count, GE01 transaction count,
    and IEA01 group count.
  • Normalization: converts single or multiple PO1 purchase order lines into the
    canonical CommonTransaction schema while preserving rich metadata in raw_data.
"""
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple, Union

from app.parsers.base import BaseParser, ParsingResult
from app.schemas.transaction import CommonTransaction


@dataclass
class EDISegment:
    """Represents a single parsed EDI segment with index and raw elements."""
    segment_id: str
    elements: List[str]
    segment_index: int
    raw_text: str

    def get_element(self, index: int, default: str = "") -> str:
        """1-indexed element accessor matching standard EDI notation (e.g. BEG03 is index 3)."""
        if index < len(self.elements):
            return self.elements[index].strip()
        return default


@dataclass
class EDIDelimiters:
    """Holds detected delimiters for an EDI document."""
    element_sep: str
    component_sep: str
    segment_term: str


class EDIParser(BaseParser):
    """Parses ANSI X12 850 Purchase Order documents into CommonTransaction records."""

    SUPPORTED_TRANSACTION_TYPES = {"850"}

    # Supported product identification qualifiers in PO1 (PO106, PO108, etc.)
    PRODUCT_QUALIFIERS = {
        "BP": "Buyer's Part Number",
        "VN": "Vendor's Item Number",
        "UP": "UPC Code",
        "IN": "Buyer's Item Number",
        "VC": "Vendor's Catalog Number",
        "MG": "Manufacturer's Part Number",
        "SK": "SKU",
        "CB": "Buyer's Catalog Number",
    }

    # ── Delimiter Detection ───────────────────────────────────────────────────
    def detect_delimiters(self, text: str) -> Tuple[Optional[EDIDelimiters], Optional[str]]:
        """
        Dynamically detects EDI delimiters from the ISA segment.

        X12 ISA Header Specification:
          • Chars 0..2   : 'ISA'
          • Char 3       : Element separator (e.g. '*' or '|')
          • Elements     : 16 element separators separating ISA01..ISA16
          • ISA16        : Component element separator (e.g. ':', '>', '^')
          • Terminator   : Character immediately following ISA16 (e.g. '~' or '\n')
        """
        clean_text = text.lstrip()
        if not clean_text:
            return None, "File is empty."

        if not clean_text.startswith("ISA"):
            return None, "Document does not start with an ISA interchange header."

        if len(clean_text) < 50:
            return None, "Interchange header (ISA) is truncated or shorter than 106 characters."

        element_sep = clean_text[3]
        if element_sep.isalnum() or element_sep in (" ", "\t", "\r", "\n", ""):
            return None, f"Invalid element separator '{element_sep}' detected at position 4."

        # Search for the 16 element separators within the first 140 characters
        search_window = clean_text[:140]
        sep_indices = [i for i, c in enumerate(search_window) if c == element_sep]

        if len(sep_indices) < 16:
            return None, "Interchange header (ISA) is truncated or shorter than 106 characters."

        pos16 = sep_indices[15]
        if pos16 + 2 >= len(clean_text):
            return None, "Interchange header (ISA) is truncated or shorter than 106 characters."

        component_sep = clean_text[pos16 + 1]
        segment_term = clean_text[pos16 + 2]

        if not segment_term or segment_term in (element_sep, component_sep):
            return None, f"Invalid or colliding segment terminator '{segment_term}'."

        return EDIDelimiters(
            element_sep=element_sep,
            component_sep=component_sep,
            segment_term=segment_term,
        ), None

    # ── Segment Tokenization ──────────────────────────────────────────────────
    def tokenize_segments(self, text: str, delimiters: EDIDelimiters) -> List[EDISegment]:
        """Splits the raw text into a sequence of EDISegment objects."""
        # Split by segment terminator
        raw_chunks = text.split(delimiters.segment_term)
        segments: List[EDISegment] = []

        seg_idx = 0
        for chunk in raw_chunks:
            # Strip surrounding whitespace and newlines
            clean_chunk = chunk.strip()
            if not clean_chunk:
                continue

            # Split by element separator
            raw_elements = clean_chunk.split(delimiters.element_sep)
            # Remove any trailing empty elements caused by trailing separators
            elements = [e.strip() for e in raw_elements]
            if not elements or not elements[0]:
                continue

            segment_id = elements[0].upper()
            segments.append(
                EDISegment(
                    segment_id=segment_id,
                    elements=elements,
                    segment_index=seg_idx + 1,  # 1-indexed for reporting
                    raw_text=clean_chunk,
                )
            )
            seg_idx += 1

        return segments

    # ── Date Normalizer ───────────────────────────────────────────────────────
    @staticmethod
    def normalize_edi_date(raw_date: str) -> Tuple[Optional[str], Optional[str]]:
        """
        Normalizes X12 date representations (YYYYMMDD or YYMMDD) to YYYY-MM-DD.
        Returns (formatted_date, error_message).
        """
        clean = (raw_date or "").strip()
        if not clean:
            return None, "Date value is empty."

        # Already formatted as YYYY-MM-DD
        if re.match(r"^\d{4}-\d{2}-\d{2}$", clean):
            return clean, None

        # YYYYMMDD (8 digits)
        if len(clean) == 8 and clean.isdigit():
            try:
                dt = datetime.strptime(clean, "%Y%m%d")
                return dt.strftime("%Y-%m-%d"), None
            except ValueError:
                return None, f"Invalid calendar date '{clean}'."

        # YYMMDD (6 digits, century inferral 2000+)
        if len(clean) == 6 and clean.isdigit():
            try:
                dt = datetime.strptime(clean, "%y%m%d")
                return dt.strftime("%Y-%m-%d"), None
            except ValueError:
                return None, f"Invalid calendar date '{clean}'."

        return None, f"Unrecognized EDI date format '{clean}'. Expected YYYYMMDD or YYMMDD."

    # ── Main Parse Method ─────────────────────────────────────────────────────
    def parse(
        self,
        file_path: Union[Path, str],
        content_bytes: Optional[bytes] = None,
    ) -> ParsingResult:
        result = ParsingResult(file_format="EDI")

        # 1. Read content bytes
        try:
            raw_bytes = self.read_content_bytes(file_path, content_bytes)
        except Exception as exc:
            result.add_error(
                code="FILE_READ_ERROR",
                message=f"Failed to read EDI file: {exc}",
            )
            return result

        # 2. Check for empty file
        if not raw_bytes or not raw_bytes.strip():
            result.add_error(
                code="EMPTY_FILE",
                message="EDI file is empty (0 bytes or only whitespace).",
            )
            return result

        # 3. Decode text safely (UTF-8 with BOM handling, fallback to latin-1)
        try:
            text_content = raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError:
            try:
                text_content = raw_bytes.decode("latin-1")
                result.add_warning(
                    code="ENCODING_FALLBACK",
                    message="EDI file was decoded using latin-1 encoding fallback.",
                    source_location="File",
                )
            except Exception as exc:
                result.add_error(
                    code="ENCODING_ERROR",
                    message=f"Failed to decode EDI content: {exc}",
                )
                return result

        # 4. Delimiter Detection
        delimiters, delim_err = self.detect_delimiters(text_content)
        if delim_err:
            if "does not start with an ISA" in delim_err:
                result.add_error(code="MISSING_ISA", message=delim_err, source_location="Position 1")
            elif "empty" in delim_err.lower():
                result.add_error(code="EMPTY_FILE", message=delim_err, source_location="File")
            else:
                result.add_error(code="INVALID_DELIMITERS", message=delim_err, source_location="Header")
            return result

        # 5. Tokenize Segments
        segments = self.tokenize_segments(text_content, delimiters)
        if not segments:
            result.add_error(
                code="MALFORMED_EDI",
                message="No valid segments could be extracted after delimiter tokenization.",
            )
            return result

        # 6. Structural & Sequence Checks
        segment_ids = [s.segment_id for s in segments]

        # 6.1 Check required interchange envelope segments
        envelope_segments = ["ISA", "GS", "ST", "SE", "GE", "IEA"]
        for req in envelope_segments:
            if req not in segment_ids:
                result.add_error(
                    code=f"MISSING_{req}",
                    message=f"Required segment '{req}' is missing from the EDI document.",
                    source_location=f"Expected segment {req}",
                    field_name=req,
                )

        if any(req not in segment_ids for req in envelope_segments):
            return result

        # 6.2 Check segment ordering of envelope
        isa_pos = segment_ids.index("ISA")
        gs_pos = segment_ids.index("GS")
        st_pos = segment_ids.index("ST")
        se_pos = segment_ids.index("SE")
        ge_pos = segment_ids.index("GE")
        iea_pos = segment_ids.index("IEA")

        if not (isa_pos < gs_pos < st_pos < se_pos < ge_pos < iea_pos):
            result.add_error(
                code="MALFORMED_EDI",
                message=(
                    "Incorrect segment ordering in interchange envelope. "
                    "Expected order: ISA -> GS -> ST -> ... -> SE -> GE -> IEA."
                ),
                source_location="Interchange envelope",
            )
            return result

        # 6.3 Collect all ST..SE transaction set blocks inside GS..GE
        st_positions = [
            i for i, sid in enumerate(segment_ids) if gs_pos < i < ge_pos and sid == "ST"
        ]
        se_positions = [
            i for i, sid in enumerate(segment_ids) if gs_pos < i < ge_pos and sid == "SE"
        ]

        if not st_positions or not se_positions or len(st_positions) != len(se_positions):
            result.add_error(
                code="MALFORMED_EDI",
                message="Unmatched or misplaced ST/SE transaction set envelope segments within GS..GE.",
                source_location="Transaction set envelope",
            )
            return result

        st_se_pairs: List[Tuple[int, int]] = list(zip(st_positions, se_positions))
        for idx_pair, (cur_st_pos, cur_se_pos) in enumerate(st_se_pairs):
            if cur_st_pos >= cur_se_pos:
                result.add_error(
                    code="MALFORMED_EDI",
                    message="ST segment must appear before its matching SE segment.",
                    source_location=f"Segment {segments[cur_st_pos].segment_index} (ST)",
                )
                return result
            if idx_pair + 1 < len(st_se_pairs) and st_se_pairs[idx_pair + 1][0] < cur_se_pos:
                result.add_error(
                    code="MALFORMED_EDI",
                    message="Overlapping ST..SE transaction set envelopes detected.",
                    source_location=f"Segment {segments[st_se_pairs[idx_pair + 1][0]].segment_index} (ST)",
                )
                return result

        # Check for stray BEG placed outside any ST..SE envelope
        for idx_seg, sid in enumerate(segment_ids):
            if sid == "BEG" and not any(s < idx_seg < e for s, e in st_se_pairs):
                result.add_error(
                    code="MALFORMED_EDI",
                    message="BEG segment must appear inside the transaction set between ST and SE.",
                    source_location=f"Segment {segments[idx_seg].segment_index} (BEG)",
                )
                return result

        # 8. Envelope Control Number & Count Validation (ISA/IEA, GS/GE)
        isa_seg = segments[isa_pos]
        ge_seg = segments[ge_pos]
        iea_seg = segments[iea_pos]
        gs_seg = segments[gs_pos]

        # 8.1 Interchange Control Number (ISA13 vs IEA02)
        isa13 = isa_seg.get_element(13)
        iea02 = iea_seg.get_element(2)
        if isa13 != iea02:
            result.add_error(
                code="CONTROL_NUMBER_MISMATCH",
                message=(
                    f"Interchange control number mismatch: ISA13 '{isa13}' "
                    f"does not match IEA02 '{iea02}'."
                ),
                source_location=f"Segment {iea_seg.segment_index} (IEA)",
                field_name="IEA02",
            )

        # 8.2 Functional Group Control Number (GS06 vs GE02)
        gs06 = gs_seg.get_element(6)
        ge02 = ge_seg.get_element(2)
        if gs06 != ge02:
            result.add_error(
                code="CONTROL_NUMBER_MISMATCH",
                message=(
                    f"Functional group control number mismatch: GS06 '{gs06}' "
                    f"does not match GE02 '{ge02}'."
                ),
                source_location=f"Segment {ge_seg.segment_index} (GE)",
                field_name="GE02",
            )

        # 8.5 GE01 Transaction Set Count in Functional Group
        ge01_raw = ge_seg.get_element(1)
        try:
            expected_ge_count = int(ge01_raw)
            actual_ge_count = sum(1 for s in segments[gs_pos:ge_pos] if s.segment_id == "ST")
            if expected_ge_count != actual_ge_count:
                result.add_error(
                    code="INVALID_TRANSACTION_COUNT",
                    message=(
                        f"Functional group transaction count mismatch: GE01 declares {expected_ge_count} "
                        f"transaction sets, but actual count is {actual_ge_count}."
                    ),
                    source_location=f"Segment {ge_seg.segment_index} (GE)",
                    field_name="GE01",
                )
        except ValueError:
            result.add_error(
                code="INVALID_TRANSACTION_COUNT",
                message=f"GE01 count value '{ge01_raw}' is not a valid integer.",
                source_location=f"Segment {ge_seg.segment_index} (GE)",
                field_name="GE01",
            )

        # 8.6 IEA01 Functional Group Count in Interchange
        iea01_raw = iea_seg.get_element(1)
        try:
            expected_iea_count = int(iea01_raw)
            actual_iea_count = sum(1 for s in segments if s.segment_id == "GS")
            if expected_iea_count != actual_iea_count:
                result.add_error(
                    code="INVALID_GROUP_COUNT",
                    message=(
                        f"Interchange functional group count mismatch: IEA01 declares {expected_iea_count} "
                        f"groups, but actual count is {actual_iea_count}."
                    ),
                    source_location=f"Segment {iea_seg.segment_index} (IEA)",
                    field_name="IEA01",
                )
        except ValueError:
            result.add_error(
                code="INVALID_GROUP_COUNT",
                message=f"IEA01 count value '{iea01_raw}' is not a valid integer.",
                source_location=f"Segment {iea_seg.segment_index} (IEA)",
                field_name="IEA01",
            )

        # 9. Extract Shared Interchange/Group Header Information
        sender_id = isa_seg.get_element(6) or gs_seg.get_element(2) or None
        receiver_id = isa_seg.get_element(8) or gs_seg.get_element(3) or None

        # Process each ST..SE transaction set sequentially
        for st_idx, (st_pos, se_pos) in enumerate(st_se_pairs):
            st_seg = segments[st_pos]
            se_seg = segments[se_pos]
            st_slice = segments[st_pos : se_pos + 1]
            st_slice_ids = [s.segment_id for s in st_slice]

            # Check ST01 Transaction Set Type (e.g. 850 vs unsupported 810/856)
            st_type = st_seg.get_element(1)
            if st_type != "850":
                result.add_error(
                    code="UNSUPPORTED_TRANSACTION_TYPE",
                    message=(
                        f"Transaction set '{st_type}' is not supported in Phase 6. "
                        "Phase 6 supports ANSI X12 850 Purchase Order transactions."
                    ),
                    source_location=f"Segment {st_seg.segment_index} (ST)",
                    field_name="ST01",
                )
                continue

            # Check 850-specific required segments: BEG and PO1 within this ST..SE
            missing_inner = False
            for req in ["BEG", "PO1"]:
                if req not in st_slice_ids:
                    result.add_error(
                        code=f"MISSING_{req}",
                        message=f"Required segment '{req}' is missing from the 850 Purchase Order document.",
                        source_location=f"Expected segment {req}",
                        field_name=req,
                    )
                    missing_inner = True
            if missing_inner:
                continue

            # 8.3 Transaction Set Control Number (ST02 vs SE02)
            st02 = st_seg.get_element(2)
            se02 = se_seg.get_element(2)
            if st02 != se02:
                result.add_error(
                    code="CONTROL_NUMBER_MISMATCH",
                    message=(
                        f"Transaction set control number mismatch: ST02 '{st02}' "
                        f"does not match SE02 '{se02}'."
                    ),
                    source_location=f"Segment {se_seg.segment_index} (SE)",
                    field_name="SE02",
                )

            # 8.4 SE01 Segment Count (from ST through SE inclusive)
            se01_raw = se_seg.get_element(1)
            try:
                expected_se_count = int(se01_raw)
                actual_se_count = (se_pos - st_pos) + 1
                if expected_se_count != actual_se_count:
                    result.add_error(
                        code="INVALID_SEGMENT_COUNT",
                        message=(
                            f"Transaction set segment count mismatch: SE01 declares {expected_se_count} "
                            f"segments, but actual count from ST to SE is {actual_se_count}."
                        ),
                        source_location=f"Segment {se_seg.segment_index} (SE)",
                        field_name="SE01",
                    )
            except ValueError:
                result.add_error(
                    code="INVALID_SEGMENT_COUNT",
                    message=f"SE01 count value '{se01_raw}' is not a valid integer.",
                    source_location=f"Segment {se_seg.segment_index} (SE)",
                    field_name="SE01",
                )

            beg_seg = next(s for s in st_slice if s.segment_id == "BEG")
            po_number = beg_seg.get_element(3)
            po_type = beg_seg.get_element(2)
            raw_po_date = beg_seg.get_element(5)

            if not po_number:
                result.add_error(
                    code="MISSING_BEG",
                    message="BEG segment is missing required Purchase Order Number (BEG03).",
                    source_location=f"Segment {beg_seg.segment_index} (BEG)",
                    field_name="BEG03",
                )

            po_date_normalized = None
            if raw_po_date:
                po_date_normalized, date_err = self.normalize_edi_date(raw_po_date)
                if date_err:
                    result.add_warning(
                        code="INVALID_DATE",
                        message=f"Date '{raw_po_date}' in BEG05 could not be normalized: {date_err}",
                        source_location=f"Segment {beg_seg.segment_index} (BEG)",
                        field_name="BEG05",
                    )
                    po_date_normalized = raw_po_date
            else:
                result.add_warning(
                    code="MISSING_DATE",
                    message="BEG segment does not specify a purchase order date (BEG05).",
                    source_location=f"Segment {beg_seg.segment_index} (BEG)",
                    field_name="BEG05",
                )

            # Collect REF reference identifiers within this ST..SE
            ref_dict: Dict[str, str] = {}
            for s in segments[st_pos:se_pos]:
                if s.segment_id == "REF":
                    ref_qual = s.get_element(1)
                    ref_val = s.get_element(2)
                    if ref_qual:
                        ref_dict[ref_qual] = ref_val

            # Collect N1 party information (e.g. Buyer 'BY', Seller 'SE') within this ST..SE
            party_dict: Dict[str, Dict[str, str]] = {}
            for s in segments[st_pos:se_pos]:
                if s.segment_id == "N1":
                    party_role = s.get_element(1)
                    party_name = s.get_element(2)
                    id_code_qual = s.get_element(3)
                    id_code = s.get_element(4)
                    if party_role:
                        party_dict[party_role] = {
                            "name": party_name,
                            "id_qualifier": id_code_qual,
                            "id": id_code,
                        }

            # 10. Extract PO1 Line Items
            po1_segments = [s for s in segments[st_pos:se_pos] if s.segment_id == "PO1"]
            if not po1_segments:
                result.add_error(
                    code="MISSING_PO1",
                    message="No purchase order line items (PO1 segments) found in the 850 transaction set.",
                    source_location=f"Transaction set {st02}",
                    field_name="PO1",
                )
                continue

            # 11. Normalize PO1 Line Items to CommonTransaction
            for idx, po1 in enumerate(po1_segments):
                line_no = po1.get_element(1) or str(idx + 1)
                raw_qty = po1.get_element(2)
                uom = po1.get_element(3)
                unit_price = po1.get_element(4)

                # Extract Product ID from PO1 qualifier/value pairs
                product_id: Optional[str] = None
                product_qualifier: Optional[str] = None

                elem_len = len(po1.elements)
                for pair_idx in range(6, elem_len, 2):
                    if pair_idx < elem_len and pair_idx + 1 < elem_len:
                        qual = po1.elements[pair_idx].strip().upper()
                        val = po1.elements[pair_idx + 1].strip()
                        if qual in self.PRODUCT_QUALIFIERS or not product_id:
                            product_qualifier = qual
                            product_id = val
                            if qual in self.PRODUCT_QUALIFIERS:
                                break

                if not product_id and elem_len > 7:
                    product_id = po1.elements[7].strip()

                if not product_id:
                    result.add_warning(
                        code="MISSING_PRODUCT_ID",
                        message=f"PO1 line {line_no} does not contain a recognized product identifier.",
                        source_location=f"Segment {po1.segment_index} (PO1 line {line_no})",
                        field_name="PO107",
                    )

                parsed_qty, qty_err = self.parse_numeric_quantity(
                    raw_qty,
                    source_location=f"PO1 line {line_no}",
                )
                if qty_err:
                    result.add_error(
                        code="INVALID_QUANTITY",
                        message=qty_err,
                        source_location=f"Segment {po1.segment_index} (PO1 line {line_no})",
                        field_name="PO102",
                    )
                    continue

                raw_data: Dict[str, Any] = {
                    "transaction_type": "850",
                    "purchase_order_type": po_type,
                    "po_line_number": line_no,
                    "unit_of_measure": uom,
                    "unit_price": unit_price,
                    "product_qualifier": product_qualifier,
                    "reference_information": ref_dict,
                    "parties": party_dict,
                    "interchange_control_number": isa13,
                    "group_control_number": gs06,
                    "transaction_set_control_number": st02,
                    "transaction_set_index": st_idx,
                    "raw_segment_elements": po1.elements,
                }

                try:
                    tx_record = CommonTransaction(
                        transaction_id=po_number or f"PO_UNKNOWN_{line_no}",
                        sender_id=sender_id,
                        receiver_id=receiver_id,
                        transaction_date=po_date_normalized,
                        product_id=product_id,
                        quantity=parsed_qty,
                        status="ACTIVE",
                        source_location=f"PO1 line {line_no}",
                        raw_data=raw_data,
                    )
                    result.transactions.append(tx_record)
                except Exception as exc:
                    result.add_error(
                        code="TRANSACTION_CONSTRUCTION_ERROR",
                        message=f"Failed to construct normalized transaction for PO1 line {line_no}: {exc}",
                        source_location=f"PO1 line {line_no}",
                    )

        return result
