"""
app/troubleshooting/engine.py
─────────────────────────────
Deterministic, read-only Troubleshooting Engine for Phase 9.

Translates persisted Phase 7 validation errors/warnings and Phase 8 duplicate
records into understandable explanations, plausible causes, inspection checks,
and recommended corrective actions.
"""
from typing import Dict, List, Optional, Sequence, Tuple

from app.models.duplicate_record import DuplicateRecord
from app.models.transaction import Transaction
from app.models.validation_error import ValidationError
from app.schemas.troubleshooting import (
    DuplicateTroubleshootingContext,
    TroubleshootingClassification,
    TroubleshootingGuidanceItem,
    TroubleshootingSummary,
)
from app.troubleshooting.catalog import TroubleshootingRuleEntry, get_rule_entry


def _format_rule_title(code: str) -> str:
    """Formats an unknown snake/upper code into a readable title."""
    cleaned = (code or "UNKNOWN_ISSUE").strip().replace("_", " ").title()
    return cleaned or "Unknown Issue"


class TroubleshootingEngine:
    """
    Pure, stateless troubleshooting engine translating validation findings and
    duplicate records into structured guidance.
    """

    def diagnose_validation_error(
        self,
        error: ValidationError,
    ) -> TroubleshootingGuidanceItem:
        """Translates a single ValidationError ORM row into TroubleshootingGuidanceItem."""
        raw_code = (error.error_code or "UNKNOWN_ERROR").strip().upper()
        raw_severity = (error.severity or "ERROR").strip().upper()
        classification: TroubleshootingClassification = (
            "WARNING" if raw_severity == "WARNING" else "ERROR"
        )
        preserved_severity = "WARNING" if raw_severity == "WARNING" else (error.severity or "ERROR")

        entry: Optional[TroubleshootingRuleEntry] = get_rule_entry(raw_code)
        if entry is not None:
            actions = list(entry.recommended_actions)
            if (
                error.suggested_resolution
                and error.suggested_resolution.strip()
                and error.suggested_resolution.strip() not in actions
            ):
                actions.insert(0, error.suggested_resolution.strip())

            return TroubleshootingGuidanceItem(
                error_code=raw_code,
                error_title=entry.title,
                classification=classification,
                severity=preserved_severity,
                field_name=error.field_name,
                actual_value=error.actual_value,
                expected_value=error.expected_value,
                original_description=error.description,
                human_explanation=entry.human_explanation,
                possible_causes=list(entry.possible_causes),
                what_to_check=list(entry.what_to_check),
                recommended_actions=actions,
                source_location=error.source_location,
                transaction_id=error.transaction_id,
                rule_match_status="MATCHED",
                duplicate_context=None,
            )

        # Graceful fallback for unsupported / unrecognized error codes
        field_label = error.field_name or "the affected field"
        fallback_explanation = (
            f"Validation reported '{raw_code}' on {field_label}. "
            f"{error.description or 'No additional catalog explanation is available for this code.'}"
        ).strip()

        fallback_actions: List[str] = []
        if error.suggested_resolution and error.suggested_resolution.strip():
            fallback_actions.append(error.suggested_resolution.strip())
        fallback_actions.extend(
            [
                f"Inspect {field_label} at {error.source_location or 'the reported transaction location'}.",
                "Compare the supplied value with your source document and trading partner specifications.",
                "Correct any discrepancy in the source system and re-validate the file.",
            ]
        )

        return TroubleshootingGuidanceItem(
            error_code=raw_code,
            error_title=_format_rule_title(raw_code),
            classification=classification,
            severity=preserved_severity,
            field_name=error.field_name,
            actual_value=error.actual_value,
            expected_value=error.expected_value,
            original_description=error.description,
            human_explanation=fallback_explanation,
            possible_causes=[
                f"The value provided for {field_label} may not satisfy partner or format requirements.",
                "An upstream data export or transformation may have produced an unexpected value.",
            ],
            what_to_check=[
                f"Check {field_label} (actual: '{error.actual_value}', expected: '{error.expected_value}').",
                f"Review source location '{error.source_location}' in the original uploaded file."
                if error.source_location
                else "Review the affected transaction in the original uploaded file.",
            ],
            recommended_actions=fallback_actions,
            source_location=error.source_location,
            transaction_id=error.transaction_id,
            rule_match_status="FALLBACK",
            duplicate_context=None,
        )

    def diagnose_duplicate_record(
        self,
        dup: DuplicateRecord,
        *,
        focus_file_id: Optional[int] = None,
        focus_tx_record_id: Optional[int] = None,
        partner_lookup: Optional[Dict[int, Transaction]] = None,
    ) -> TroubleshootingGuidanceItem:
        """
        Translates a Phase 8 DuplicateRecord (WITHIN_FILE or CROSS_FILE) into
        TroubleshootingGuidanceItem with rich DuplicateTroubleshootingContext.
        """
        dup_type = (dup.duplicate_type or "UNKNOWN_DUPLICATE").strip().upper()
        entry = get_rule_entry(dup_type)

        # Determine perspective role (ORIGINAL vs DUPLICATE vs BOTH)
        role: str = "DUPLICATE"
        if focus_tx_record_id is not None:
            is_orig = dup.original_transaction_record_id == focus_tx_record_id
            is_dup = dup.duplicate_transaction_record_id == focus_tx_record_id
            if is_orig and is_dup:
                role = "BOTH"
            elif is_orig:
                role = "ORIGINAL"
            else:
                role = "DUPLICATE"
        elif focus_file_id is not None:
            is_orig_file = dup.original_file_id == focus_file_id
            is_dup_file = dup.duplicate_file_id == focus_file_id
            if is_orig_file and is_dup_file:
                role = "BOTH"
            elif is_orig_file:
                role = "ORIGINAL"
            else:
                role = "DUPLICATE"

        tx_map = partner_lookup or {}
        ref_tx = (
            tx_map.get(dup.duplicate_transaction_record_id)
            if dup.duplicate_transaction_record_id is not None
            else None
        ) or (
            tx_map.get(dup.original_transaction_record_id)
            if dup.original_transaction_record_id is not None
            else None
        )

        dup_context = DuplicateTroubleshootingContext(
            duplicate_record_id=dup.id,
            duplicate_type=dup_type,
            role_in_issue=role,  # type: ignore[arg-type]
            original_transaction_id=dup.original_transaction_id,
            duplicate_transaction_id=dup.duplicate_transaction_id,
            original_transaction_record_id=dup.original_transaction_record_id,
            duplicate_transaction_record_id=dup.duplicate_transaction_record_id,
            original_file_id=dup.original_file_id,
            duplicate_file_id=dup.duplicate_file_id,
            original_source_location=dup.original_source_location,
            duplicate_source_location=dup.source_location,
            identity_key_fields=["sender_id", "receiver_id", "transaction_id"],
            sender_id=ref_tx.sender_id if ref_tx is not None else None,
            receiver_id=ref_tx.receiver_id if ref_tx is not None else None,
            detected_at=dup.detected_at,
        )

        # Build context-enriched explanation without modifying catalog immutability
        if entry is not None:
            if dup_type == "CROSS_FILE" and role == "ORIGINAL":
                explanation = (
                    f"{entry.human_explanation} This file contains the ORIGINAL occurrence "
                    f"(file ID {dup.original_file_id}), which was later repeated in file ID "
                    f"{dup.duplicate_file_id}."
                )
            elif dup_type == "CROSS_FILE":
                explanation = (
                    f"{entry.human_explanation} Original occurrence is in file ID "
                    f"{dup.original_file_id} (transaction record ID "
                    f"{dup.original_transaction_record_id})."
                )
            else:
                explanation = entry.human_explanation

            return TroubleshootingGuidanceItem(
                error_code=dup_type,
                error_title=entry.title,
                classification="DUPLICATE",
                severity="DUPLICATE",
                field_name="transaction_id",
                actual_value=dup.duplicate_transaction_id,
                expected_value="Unique (sender_id, receiver_id, transaction_id)",
                original_description=dup.details,
                human_explanation=explanation,
                possible_causes=list(entry.possible_causes),
                what_to_check=list(entry.what_to_check),
                recommended_actions=list(entry.recommended_actions),
                source_location=dup.original_source_location if role == "ORIGINAL" else dup.source_location,
                transaction_id=dup.duplicate_transaction_id,
                rule_match_status="MATCHED",
                duplicate_context=dup_context,
            )

        # Graceful fallback if an unrecognized duplicate_type is ever encountered
        return TroubleshootingGuidanceItem(
            error_code=dup_type,
            error_title=_format_rule_title(dup_type),
            classification="DUPLICATE",
            severity="DUPLICATE",
            field_name="transaction_id",
            actual_value=dup.duplicate_transaction_id,
            expected_value="Unique (sender_id, receiver_id, transaction_id)",
            original_description=dup.details,
            human_explanation=(
                f"Duplicate detection flagged '{dup_type}' for transaction "
                f"'{dup.duplicate_transaction_id}'."
            ),
            possible_causes=[
                "The same transaction identifier may have been submitted more than once for the same trading partners.",
            ],
            what_to_check=[
                "Compare the original and duplicate file/transaction references.",
            ],
            recommended_actions=[
                "Verify whether the transaction was already submitted.",
                "Check transaction history and confirm the authoritative submission before taking action.",
            ],
            source_location=dup.source_location,
            transaction_id=dup.duplicate_transaction_id,
            rule_match_status="FALLBACK",
            duplicate_context=dup_context,
        )

    def build_guidance_and_summary(
        self,
        *,
        validation_errors: Sequence[ValidationError],
        duplicate_records: Sequence[DuplicateRecord],
        focus_file_id: Optional[int] = None,
        focus_tx_record_id: Optional[int] = None,
        partner_lookup: Optional[Dict[int, Transaction]] = None,
    ) -> Tuple[List[TroubleshootingGuidanceItem], TroubleshootingSummary]:
        """Generates all troubleshooting items and separate classification summary counts."""
        items: List[TroubleshootingGuidanceItem] = []

        for err in validation_errors:
            items.append(self.diagnose_validation_error(err))

        for dup in duplicate_records:
            items.append(
                self.diagnose_duplicate_record(
                    dup,
                    focus_file_id=focus_file_id,
                    focus_tx_record_id=focus_tx_record_id,
                    partner_lookup=partner_lookup,
                )
            )

        error_count = sum(1 for item in items if item.classification == "ERROR")
        warning_count = sum(1 for item in items if item.classification == "WARNING")
        duplicate_count = sum(1 for item in items if item.classification == "DUPLICATE")
        matched_count = sum(1 for item in items if item.rule_match_status == "MATCHED")
        fallback_count = sum(1 for item in items if item.rule_match_status == "FALLBACK")

        summary = TroubleshootingSummary(
            total_items=len(items),
            error_count=error_count,
            warning_count=warning_count,
            duplicate_count=duplicate_count,
            matched_rule_count=matched_count,
            fallback_count=fallback_count,
        )
        return items, summary


# Shared singleton instance
troubleshooting_engine = TroubleshootingEngine()
