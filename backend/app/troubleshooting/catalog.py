"""
app/troubleshooting/catalog.py
──────────────────────────────
Maintainable, deterministic Python rule catalog mapping Phase 7 validation codes
and Phase 8 duplicate detection types (WITHIN_FILE, CROSS_FILE) to human-readable
explanations, plausible possible causes, inspection checklists, and corrective actions.

Design principles:
  • Never asserts an unproven confirmed root cause; causes are framed as possibilities.
  • Covers every active rule code in app/validators/rules.py and exact Phase 8
    persisted duplicate types in app/validators/duplicate_detector.py.
  • Easy to extend in later phases by registering additional TroubleshootingRuleEntry
    instances without database migrations or external dependencies.
"""
from dataclasses import dataclass
from typing import Dict, List, Literal, Tuple


@dataclass(frozen=True)
class TroubleshootingRuleEntry:
    """Immutable catalog definition for a single validation code or duplicate type."""

    code: str
    title: str
    classification: Literal["ERROR", "WARNING", "DUPLICATE"]
    human_explanation: str
    possible_causes: Tuple[str, ...]
    what_to_check: Tuple[str, ...]
    recommended_actions: Tuple[str, ...]


_CATALOG_ENTRIES: Tuple[TroubleshootingRuleEntry, ...] = (
    # ── Phase 7 Validation Errors ─────────────────────────────────────────────
    TroubleshootingRuleEntry(
        code="TRANSACTION_ID_REQUIRED",
        title="Missing or Blank Transaction ID",
        classification="ERROR",
        human_explanation=(
            "Every transaction must include a unique business identifier (such as a Purchase Order "
            "number or transaction ID). The supplied value is missing or contains only spaces."
        ),
        possible_causes=(
            "The source ERP or integration mapping left the transaction identifier blank.",
            "An upstream export truncated or skipped the ID column or XML/JSON property.",
            "In ANSI X12 850 EDI, the BEG03 purchase order number element may be empty.",
        ),
        what_to_check=(
            "Inspect the transaction_id field (or BEG03 segment in X12 850) at the reported source location.",
            "Check the source file header or field mapping to verify the ID column name matches.",
        ),
        recommended_actions=(
            "Locate the corresponding order or business document in your source system.",
            "Populate a valid, non-empty transaction_id (or BEG03 value).",
            "Re-upload and re-validate the corrected transaction file.",
        ),
    ),
    TroubleshootingRuleEntry(
        code="SENDER_ID_REQUIRED",
        title="Missing Sender Partner ID",
        classification="ERROR",
        human_explanation=(
            "The transaction does not specify which trading partner or organization sent it. "
            "A valid sender_id is required to route, audit, and isolate partner transactions."
        ),
        possible_causes=(
            "The sender partner code was omitted during file generation.",
            "The field mapping for sender_id (or ISA06/GS02 in EDI) did not extract a value.",
            "A manual CSV or JSON upload left the SenderID cell or property empty.",
        ),
        what_to_check=(
            "Verify sender_id (or ISA06/GS02 in EDI files) at the reported source location.",
            "Confirm trading partner configuration in the upstream export profile.",
        ),
        recommended_actions=(
            "Fill in the authorized sender partner identifier in the source transaction.",
            "If an integration template omitted the column/tag, update the export mapping.",
            "Re-upload and re-validate the updated file.",
        ),
    ),
    TroubleshootingRuleEntry(
        code="RECEIVER_ID_REQUIRED",
        title="Missing Receiver Partner ID",
        classification="ERROR",
        human_explanation=(
            "The transaction does not specify the intended receiving organization or partner. "
            "A non-empty receiver_id is mandatory for B2B routing and partner verification."
        ),
        possible_causes=(
            "The receiver partner identifier was omitted in the outbound document.",
            "The source mapping failed to populate receiver_id (or ISA08/GS03 in EDI).",
            "An empty string or whitespace placeholder was exported instead of a partner code.",
        ),
        what_to_check=(
            "Check receiver_id (or ISA08/GS03 in X12 EDI) at the reported source location.",
            "Confirm the trading partner recipient identifier in the generating system.",
        ),
        recommended_actions=(
            "Add the correct receiver partner identifier to the transaction record.",
            "Correct the trading partner profile or mapping rule if blank across multiple rows.",
            "Regenerate and resubmit the file for validation.",
        ),
    ),
    TroubleshootingRuleEntry(
        code="TRANSACTION_DATE_REQUIRED",
        title="Missing Transaction Date",
        classification="ERROR",
        human_explanation=(
            "The transaction is missing its business transaction date. A valid date is required "
            "to track order timelines, accounting periods, and auditing."
        ),
        possible_causes=(
            "The date field was left blank in the source system before export.",
            "In X12 850 EDI, the BEG05 purchase order date element may have been omitted.",
            "An unmapped date column or tag name caused the parser to receive no date value.",
        ),
        what_to_check=(
            "Check transaction_date (or BEG05 in X12 850) at the reported source location.",
            "Confirm whether the date column/element exists in the original file.",
        ),
        recommended_actions=(
            "Verify the official order or transaction date in your source system.",
            "Populate transaction_date using YYYY-MM-DD (or YYYYMMDD in EDI BEG05).",
            "Re-upload and re-validate the corrected file.",
        ),
    ),
    TroubleshootingRuleEntry(
        code="INVALID_TRANSACTION_DATE",
        title="Invalid or Unrecognized Transaction Date",
        classification="ERROR",
        human_explanation=(
            "The supplied transaction date either uses an unsupported format or represents a "
            "calendar date that does not exist (such as February 30 or month 13)."
        ),
        possible_causes=(
            "A typographical error produced an impossible calendar date (e.g., 2026-02-30).",
            "The source application exported a locale-specific format such as MM/DD/YYYY instead of ISO YYYY-MM-DD.",
            "Non-date text or placeholder characters were placed into the date field.",
        ),
        what_to_check=(
            "Compare actual_value against expected_value (YYYY-MM-DD, ISO 8601, or YYYYMMDD).",
            "Check whether day and month values were swapped during export.",
        ),
        recommended_actions=(
            "Verify the true transaction date in the source business document.",
            "Format the date as YYYY-MM-DD (or valid YYYYMMDD in EDI BEG05).",
            "Update your export mapping if dates are consistently emitted in an unsupported regional format.",
        ),
    ),
    TroubleshootingRuleEntry(
        code="PRODUCT_ID_REQUIRED",
        title="Missing Product or SKU Identifier",
        classification="ERROR",
        human_explanation=(
            "This transaction line item does not identify which product, SKU, or service is being "
            "ordered or transmitted. A non-empty product_id is mandatory."
        ),
        possible_causes=(
            "The item master SKU or catalog part number was omitted on the order line.",
            "In X12 850 EDI, the PO1 segment may be missing product qualifier/ID pairs (such as BP or VN).",
            "A line-item description was provided without mapping the actual product code.",
        ),
        what_to_check=(
            "Inspect product_id (or PO106/PO107 qualifier pairs in EDI) at the reported source location.",
            "Check the product catalog or ERP line item to locate the valid SKU or part number.",
        ),
        recommended_actions=(
            "Populate the valid product_id / SKU on the affected transaction line.",
            "Verify EDI PO1 product qualifiers (e.g., BP, VN, UP, SK) if transmitting X12 850.",
            "Re-upload and re-validate the corrected transaction.",
        ),
    ),
    TroubleshootingRuleEntry(
        code="QUANTITY_REQUIRED",
        title="Missing Transaction Quantity",
        classification="ERROR",
        human_explanation=(
            "No quantity value was supplied for this transaction item. The system requires a "
            "positive numeric quantity to validate the order line."
        ),
        possible_causes=(
            "The quantity field was left blank in the source CSV, XML, JSON, or EDI PO102 element.",
            "A data transformation dropped the numeric field before file generation.",
        ),
        what_to_check=(
            "Inspect the quantity field (or PO102 in X12 850) at the reported source location.",
            "Check the original business order for the intended unit count.",
        ),
        recommended_actions=(
            "Enter the positive numeric quantity for the affected line item.",
            "Ensure the export template maps quantity cleanly without empty strings.",
            "Re-upload and re-validate the file.",
        ),
    ),
    TroubleshootingRuleEntry(
        code="QUANTITY_NOT_NUMERIC",
        title="Non-Numeric or Invalid Quantity Value",
        classification="ERROR",
        human_explanation=(
            "The quantity field contains a non-numeric, boolean, or non-finite value rather than "
            "a valid number greater than zero."
        ),
        possible_causes=(
            "Alphabetic characters, units of measure, or currency symbols were included inside the numeric quantity field.",
            "An upstream serializer emitted a boolean, NaN, or malformed text string.",
        ),
        what_to_check=(
            "Examine actual_value for the quantity field at the reported source location.",
            "Check whether unit-of-measure text (e.g., '10 EA') was combined into the quantity column.",
        ),
        recommended_actions=(
            "Replace the invalid quantity value with a plain positive integer or decimal number.",
            "Move any unit-of-measure labels to the dedicated unit field.",
            "Resubmit the corrected file for validation.",
        ),
    ),
    TroubleshootingRuleEntry(
        code="QUANTITY_MUST_BE_POSITIVE",
        title="Zero or Negative Quantity Supplied",
        classification="ERROR",
        human_explanation=(
            "The quantity entered for this transaction item must be strictly greater than zero. "
            "The supplied quantity is either zero or negative."
        ),
        possible_causes=(
            "A user or upstream system entered an incorrect zero or negative quantity.",
            "A credit, cancellation, or return adjustment was exported using a purchase-order quantity field.",
            "A data transformation or sign-flip mapping altered the quantity value.",
        ),
        what_to_check=(
            "Check the original purchase order or source transaction for the intended item quantity.",
            "Inspect actual_value at the reported source location to see whether it is zero or negative.",
            "Check upstream transformation rules if the original system shows a positive number.",
        ),
        recommended_actions=(
            "Correct the quantity to a positive value greater than zero in the source system if this is a standard order.",
            "If this represents a cancellation or credit memo, use the appropriate document type or status workflow instead of a negative order quantity.",
            "Regenerate and re-upload the corrected transaction file.",
        ),
    ),
    # ── Phase 7 Advisory Warnings ─────────────────────────────────────────────
    TroubleshootingRuleEntry(
        code="SAME_SENDER_AND_RECEIVER",
        title="Sender and Receiver IDs Are Identical",
        classification="WARNING",
        human_explanation=(
            "The transaction lists the exact same partner identifier for both sender_id and "
            "receiver_id. While structurally valid, self-addressed B2B transactions often signal "
            "a partner mapping error."
        ),
        possible_causes=(
            "The export job accidentally copied the sender partner code into the receiver field.",
            "This may be an intentional internal loopback or sandbox test transmission.",
        ),
        what_to_check=(
            "Compare sender_id and receiver_id on the flagged transaction.",
            "Confirm whether this file was generated for an internal transfer or an external trading partner.",
        ),
        recommended_actions=(
            "If unintended, update receiver_id (or sender_id) to the correct trading partner code.",
            "If this is an intentional internal test or inter-company transfer, no fix is required.",
        ),
    ),
    TroubleshootingRuleEntry(
        code="FUTURE_TRANSACTION_DATE",
        title="Transaction Date Is Far in the Future",
        classification="WARNING",
        human_explanation=(
            "The transaction date is more than one year ahead of today's date. The transaction is "
            "still valid, but far-future dates frequently result from a year typo."
        ),
        possible_causes=(
            "A typographical error occurred in the year component (for example, 2029 instead of 2026).",
            "This may be a valid long-term blanket order or scheduled future contract date.",
        ),
        what_to_check=(
            "Review actual_value on transaction_date and compare it against the source purchase order.",
        ),
        recommended_actions=(
            "If the year was mistyped, correct transaction_date in the source system and re-upload.",
            "If the future contract date is intentional, you may safely proceed without changes.",
        ),
    ),
    # ── Phase 8 Duplicate Detection Guidance (Actual Persisted Types Only) ────
    TroubleshootingRuleEntry(
        code="WITHIN_FILE",
        title="Duplicate Transaction Within the Same File",
        classification="DUPLICATE",
        human_explanation=(
            "This transaction uses the same trading-partner identity (sender_id, receiver_id, and "
            "transaction_id) as an earlier transaction inside the exact same uploaded file."
        ),
        possible_causes=(
            "The source file export included the same transaction record twice.",
            "In ANSI X12 850 EDI, two separate ST transaction sets inside the file reused the same BEG03 purchase order number.",
            "Upstream batch retry logic appended duplicate rows to a single export file.",
        ),
        what_to_check=(
            "Compare original_source_location and duplicate_source_location in the duplicate context.",
            "Verify whether the duplicate occurrence has identical line items/quantities or conflicting values.",
            "In EDI files, check whether separate ST..SE blocks mistakenly reused the same BEG03.",
        ),
        recommended_actions=(
            "Verify whether the transaction was meant to appear only once in this batch.",
            "Remove the unintended duplicate row or ST block in the source system.",
            "If multiple items belong on one Purchase Order in EDI 850, place them as PO1 lines inside one ST transaction rather than repeating BEG03 across ST blocks.",
        ),
    ),
    TroubleshootingRuleEntry(
        code="CROSS_FILE",
        title="Duplicate Transaction Across Uploaded Files",
        classification="DUPLICATE",
        human_explanation=(
            "A transaction with the same trading-partner identity (sender_id, receiver_id, and "
            "transaction_id) was already processed in an earlier uploaded file. The original record "
            "has been preserved unchanged."
        ),
        possible_causes=(
            "The same transaction was exported again in a subsequent batch file.",
            "A trading partner or upstream integration retried or re-transmitted an already processed order.",
            "A previously rejected or modified order reused an existing transaction_id without assigning a new identifier.",
        ),
        what_to_check=(
            "Review original_file_id and original_transaction_record_id in the duplicate context to inspect the earlier submission.",
            "Check transaction history to confirm whether the original transaction was already fulfilled or acknowledged.",
            "Verify sender_id, receiver_id, and transaction_id to ensure an existing order number was not unintentionally reused.",
        ),
        recommended_actions=(
            "Verify whether the transaction was already submitted and processed from the earlier file.",
            "Confirm whether the original transaction record is the intended authoritative submission.",
            "Contact the trading partner if the re-transmission was unexpected.",
            "Resubmit only with a corrected or distinct transaction_id if a new transaction is genuinely required by your business process.",
        ),
    ),
)

TROUBLESHOOTING_CATALOG: Dict[str, TroubleshootingRuleEntry] = {
    entry.code: entry for entry in _CATALOG_ENTRIES
}


def get_rule_entry(code: str) -> TroubleshootingRuleEntry | None:
    """Looks up a deterministic catalog entry by normalized code."""
    if not code:
        return None
    return TROUBLESHOOTING_CATALOG.get(code.strip().upper())


def list_catalog_entries() -> List[TroubleshootingRuleEntry]:
    """Returns all registered troubleshooting rule entries in catalog order."""
    return list(_CATALOG_ENTRIES)
