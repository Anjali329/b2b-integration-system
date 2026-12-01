"""
app/validators/duplicate_detector.py
────────────────────────────────────
Format-agnostic Duplicate Transaction Detector supporting both:
  1. Within-file detection using O(N) Python dictionary tracking.
  2. Cross-file detection using indexed database lookups keyed by the composite
     partner-scoped identity: (normalized sender_id, normalized receiver_id,
     normalized transaction_id).

Key design guarantees:
  • Case/whitespace normalization without modifying original Transaction data.
  • Partner isolation: identical transaction IDs from different trading partner
    pairs (sender_id, receiver_id) are NOT falsely classified as duplicates.
  • EDI 850 multi-line PO1 handling: sibling PO1 line items sharing the same
    ST envelope and BEG03 within a single file are grouped as one logical PO,
    whereas separate ST transactions reusing BEG03 ARE flagged as duplicates.
  • Safe handling of missing, empty, whitespace-only, or PO_UNKNOWN_* IDs.
"""
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.schemas.duplicate import DuplicateDetectionSummary
from app.schemas.transaction import CommonTransaction

# Composite identity tuple: (norm_sender_id, norm_receiver_id, norm_transaction_id)
TransactionIdentityKey = Tuple[str, str, str]

# EDI ST envelope identity tuple: (isa13, gs06, st02, transaction_set_index)
EDIEnvelopeKey = Tuple[str, str, str, int]


def normalize_identifier(value: Optional[str]) -> str:
    """Normalizes an identifier via strip().upper() without mutating source objects."""
    if value is None:
        return ""
    return str(value).strip().upper()


def is_valid_transaction_id_for_dedup(raw_tx_id: Optional[str]) -> bool:
    """
    Returns True only when transaction_id is a real, non-blank business identifier.
    Excludes None, empty/whitespace strings, and EDI missing-BEG03 fallback sentinels.
    """
    if raw_tx_id is None or not isinstance(raw_tx_id, str):
        return False
    cleaned = raw_tx_id.strip()
    if not cleaned:
        return False
    if cleaned.upper().startswith("PO_UNKNOWN_"):
        return False
    return True


def build_transaction_identity(
    transaction_id: Optional[str],
    sender_id: Optional[str],
    receiver_id: Optional[str],
) -> Optional[TransactionIdentityKey]:
    """
    Constructs the composite partner-scoped duplicate identity key:
      (normalized_sender_id, normalized_receiver_id, normalized_transaction_id)

    Returns None if transaction_id is missing/empty so it is never falsely paired.
    """
    if not is_valid_transaction_id_for_dedup(transaction_id):
        return None
    return (
        normalize_identifier(sender_id),
        normalize_identifier(receiver_id),
        normalize_identifier(transaction_id),
    )


def get_edi_st_envelope_key(tx: CommonTransaction) -> Optional[EDIEnvelopeKey]:
    """
    Extracts the ST transaction envelope identity for ANSI X12 850 transactions.
    Returns None for non-EDI transactions (XML, CSV, JSON).

    Uses ISA13, GS06, ST02, and parser-assigned transaction_set_index so that:
      - Multiple PO1 lines inside one ST..SE block share the exact same key.
      - Separate ST..SE blocks (even if sharing BEG03) have distinct keys.
    """
    raw = tx.raw_data if isinstance(tx.raw_data, dict) else None
    if not raw or str(raw.get("transaction_type", "")).strip() != "850":
        return None

    isa13 = str(raw.get("interchange_control_number") or "").strip()
    gs06 = str(raw.get("group_control_number") or "").strip()
    st02 = str(raw.get("transaction_set_control_number") or "").strip()
    st_idx_raw = raw.get("transaction_set_index", 0)
    try:
        st_idx = int(st_idx_raw)
    except (TypeError, ValueError):
        st_idx = 0

    return (isa13, gs06, st02, st_idx)


@dataclass
class ExistingTransactionRef:
    """Lightweight metadata for a pre-existing DB Transaction row (cross-file original)."""

    record_id: int
    file_id: int
    transaction_id: str
    sender_id: Optional[str]
    receiver_id: Optional[str]
    source_location: Optional[str] = None


@dataclass
class DetectedDuplicateMatch:
    """Internal result representing a single detected duplicate occurrence."""

    duplicate_type: str  # "WITHIN_FILE" or "CROSS_FILE"
    current_index: int
    original_index: Optional[int]  # Set for WITHIN_FILE
    original_transaction_id: str
    duplicate_transaction_id: str
    original_transaction_record_id: Optional[int]
    original_file_id: Optional[int]
    duplicate_file_id: Optional[int]
    original_source_location: Optional[str]
    source_location: Optional[str]
    details: str


class DuplicateDetector:
    """
    Detects within-file and cross-file duplicate transactions across normalized
    CommonTransaction records without modifying source transaction data.
    """

    def detect(
        self,
        transactions: Sequence[CommonTransaction],
        *,
        current_file_id: Optional[int] = None,
        existing_cross_file_map: Optional[Dict[TransactionIdentityKey, ExistingTransactionRef]] = None,
    ) -> Tuple[List[DetectedDuplicateMatch], DuplicateDetectionSummary]:
        """
        Examines a sequence of CommonTransaction records from a single file.

        Args:
            transactions: Normalized transactions parsed from the current file.
            current_file_id: Database ID of the current uploaded file (if persisted).
            existing_cross_file_map: Pre-queried earliest DB Transaction rows from
                OTHER uploaded files keyed by composite TransactionIdentityKey.

        Returns:
            (list of DetectedDuplicateMatch, DuplicateDetectionSummary)
        """
        cross_map = existing_cross_file_map or {}

        # Tracks first occurrence within the current file:
        # identity_key -> (first_index, raw_tx_id, source_location, edi_st_envelope_key)
        seen_in_file: Dict[
            TransactionIdentityKey,
            Tuple[int, str, Optional[str], Optional[EDIEnvelopeKey]],
        ] = {}

        matches: List[DetectedDuplicateMatch] = []
        within_file_count = 0
        cross_file_count = 0
        skipped_missing_id = 0

        for idx, tx in enumerate(transactions):
            identity_key = build_transaction_identity(
                transaction_id=tx.transaction_id,
                sender_id=tx.sender_id,
                receiver_id=tx.receiver_id,
            )
            if identity_key is None:
                skipped_missing_id += 1
                continue

            raw_tx_id = str(tx.transaction_id).strip()
            cur_st_env = get_edi_st_envelope_key(tx)

            if identity_key in seen_in_file:
                orig_idx, orig_tx_id, orig_loc, orig_st_env = seen_in_file[identity_key]

                # EDI 850 sibling PO1 lines inside the SAME ST transaction block
                # share BEG03 but are NOT duplicate transactions.
                if (
                    cur_st_env is not None
                    and orig_st_env is not None
                    and cur_st_env == orig_st_env
                ):
                    # However, if this PO already collided cross-file with another file,
                    # preserve consistent cross-file classification per line if applicable,
                    # or keep sibling lines marked uniquely within the file.
                    if identity_key in cross_map:
                        ext_ref = cross_map[identity_key]
                        cross_file_count += 1
                        matches.append(
                            DetectedDuplicateMatch(
                                duplicate_type="CROSS_FILE",
                                current_index=idx,
                                original_index=None,
                                original_transaction_id=ext_ref.transaction_id,
                                duplicate_transaction_id=raw_tx_id,
                                original_transaction_record_id=ext_ref.record_id,
                                original_file_id=ext_ref.file_id,
                                duplicate_file_id=current_file_id,
                                original_source_location=ext_ref.source_location,
                                source_location=tx.source_location,
                                details=(
                                    f"Transaction '{raw_tx_id}' already exists in uploaded file "
                                    f"ID {ext_ref.file_id} (transaction record ID {ext_ref.record_id})."
                                ),
                            )
                        )
                    continue

                # Genuine within-file duplicate (different row/element or different EDI ST block)
                within_file_count += 1
                matches.append(
                    DetectedDuplicateMatch(
                        duplicate_type="WITHIN_FILE",
                        current_index=idx,
                        original_index=orig_idx,
                        original_transaction_id=orig_tx_id,
                        duplicate_transaction_id=raw_tx_id,
                        original_transaction_record_id=None,  # Populated once DB rows flush
                        original_file_id=current_file_id,
                        duplicate_file_id=current_file_id,
                        original_source_location=orig_loc,
                        source_location=tx.source_location,
                        details=(
                            f"Duplicate transaction ID '{raw_tx_id}' repeated within the same file "
                            f"(first seen at {orig_loc or f'index {orig_idx}'})."
                        ),
                    )
                )
                continue

            # First time seeing this identity_key in the current file
            seen_in_file[identity_key] = (idx, raw_tx_id, tx.source_location, cur_st_env)

            # Check cross-file database index map
            if identity_key in cross_map:
                ext_ref = cross_map[identity_key]
                cross_file_count += 1
                matches.append(
                    DetectedDuplicateMatch(
                        duplicate_type="CROSS_FILE",
                        current_index=idx,
                        original_index=None,
                        original_transaction_id=ext_ref.transaction_id,
                        duplicate_transaction_id=raw_tx_id,
                        original_transaction_record_id=ext_ref.record_id,
                        original_file_id=ext_ref.file_id,
                        duplicate_file_id=current_file_id,
                        original_source_location=ext_ref.source_location,
                        source_location=tx.source_location,
                        details=(
                            f"Transaction '{raw_tx_id}' already exists in uploaded file "
                            f"ID {ext_ref.file_id} (transaction record ID {ext_ref.record_id})."
                        ),
                    )
                )

        total_examined = len(transactions)
        duplicate_transactions = len(matches)
        unique_transactions = total_examined - duplicate_transactions - skipped_missing_id

        summary = DuplicateDetectionSummary(
            total_transactions_examined=total_examined,
            unique_transactions=max(unique_transactions, 0),
            duplicate_transactions=duplicate_transactions,
            within_file_duplicates=within_file_count,
            cross_file_duplicates=cross_file_count,
            skipped_missing_id=skipped_missing_id,
        )
        return matches, summary


# Shared singleton instance
duplicate_detector = DuplicateDetector()
