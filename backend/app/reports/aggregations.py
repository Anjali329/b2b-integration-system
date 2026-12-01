"""
app/reports/aggregations.py
───────────────────────────
Shared query helpers for Phase 10 reporting and history:
  • Timezone-aware UTC date-range parsing & inclusive boundary normalization.
  • Join-safe SQL aggregations (latest ValidationRun per file, GROUP BY distributions,
    and transaction-level error correlation without cross-partner mixing).

Timezone Convention:
  All database timestamps are stored in UTC.
    - Date-only start_date ('YYYY-MM-DD') normalizes to 00:00:00.000000+00:00 (inclusive).
    - Date-only end_date   ('YYYY-MM-DD') normalizes to 23:59:59.999999+00:00 (inclusive).
    - ISO datetimes with offsets are converted to UTC; naive datetimes are treated as UTC.
"""
from datetime import date, datetime, time, timezone
import math
import re
from typing import Dict, List, Optional, Sequence, Tuple

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestError
from app.models.transaction import Transaction
from app.models.validation_error import ValidationError
from app.models.validation_run import ValidationRun
from app.schemas.reports import PaginationMeta

_DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def parse_utc_filter_datetime(
    raw_value: Optional[str],
    *,
    is_end_of_day: bool = False,
    param_name: str = "date",
) -> Optional[datetime]:
    """
    Parses a query date or ISO 8601 datetime string into a timezone-aware UTC datetime.
    Raises BadRequestError (HTTP 400) for malformed input.
    """
    if raw_value is None:
        return None

    cleaned = raw_value.strip()
    if not cleaned:
        return None

    if _DATE_ONLY_RE.match(cleaned):
        try:
            d = date.fromisoformat(cleaned)
        except ValueError as exc:
            raise BadRequestError(
                f"Invalid calendar date '{cleaned}' for '{param_name}'. Expected YYYY-MM-DD."
            ) from exc
        boundary_time = time(23, 59, 59, 999999) if is_end_of_day else time(0, 0, 0, 0)
        return datetime.combine(d, boundary_time, tzinfo=timezone.utc)

    iso_candidate = cleaned[:-1] + "+00:00" if cleaned.endswith("Z") else cleaned
    try:
        dt = datetime.fromisoformat(iso_candidate)
    except ValueError as exc:
        raise BadRequestError(
            f"Invalid datetime format '{cleaned}' for '{param_name}'. "
            "Expected YYYY-MM-DD or ISO 8601 timestamp."
        ) from exc

    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def parse_utc_date_range(
    start_date: Optional[str],
    end_date: Optional[str],
) -> Tuple[Optional[datetime], Optional[datetime]]:
    """Parses and validates an inclusive UTC [start_utc, end_utc] range."""
    start_utc = parse_utc_filter_datetime(start_date, is_end_of_day=False, param_name="start_date")
    end_utc = parse_utc_filter_datetime(end_date, is_end_of_day=True, param_name="end_date")

    if start_utc is not None and end_utc is not None and start_utc > end_utc:
        raise BadRequestError(
            "Invalid date range: 'start_date' cannot be after 'end_date'."
        )
    return start_utc, end_utc


def build_pagination_meta(total: int, page: int, page_size: int) -> PaginationMeta:
    """Computes PaginationMeta safely avoiding division by zero."""
    total_pages = math.ceil(total / page_size) if total > 0 else 0
    return PaginationMeta(
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


def fetch_latest_runs_by_file_ids(
    db: Session,
    file_ids: Sequence[int],
) -> Tuple[Dict[int, ValidationRun], Dict[int, int]]:
    """
    Returns:
      - latest_run_map: {file_id: latest ValidationRun}
      - run_count_map:  {file_id: total ValidationRun count}
    Avoids Cartesian join inflation by querying ValidationRun independently.
    """
    if not file_ids:
        return {}, {}

    rows = list(
        db.execute(
            select(ValidationRun)
            .where(ValidationRun.uploaded_file_id.in_(sorted(set(file_ids))))
            .order_by(ValidationRun.uploaded_file_id.asc(), ValidationRun.run_number.desc())
        )
        .scalars()
        .all()
    )

    latest_map: Dict[int, ValidationRun] = {}
    count_map: Dict[int, int] = {}
    for run in rows:
        fid = run.uploaded_file_id
        count_map[fid] = count_map.get(fid, 0) + 1
        if fid not in latest_map:
            latest_map[fid] = run

    return latest_map, count_map


def error_matches_transaction_row(err: ValidationError, tx: Transaction) -> bool:
    """
    Correlates a ValidationError (already scoped to tx.uploaded_file_id's ValidationRun)
    to a specific Transaction row without mixing errors across rows/partners sharing
    a transaction_id inside the same file.
    """
    if err.transaction_id != tx.transaction_id:
        return False

    # 1. A row recorded as VALID had zero errors and zero warnings
    tx_status = (tx.status or "").strip().upper()
    err_sev = (err.severity or "ERROR").strip().upper()
    if tx_status == "VALID":
        return False
    if tx_status == "WARNING" and err_sev == "ERROR":
        return False

    # 2. Scope EDI 850 PO1 line errors by po_line_number when available
    po_line_no = (
        str(tx.raw_data.get("po_line_number")).strip()
        if isinstance(tx.raw_data, dict) and tx.raw_data.get("po_line_number")
        else None
    )
    if po_line_no and err.source_location and err.source_location.startswith("PO1 line "):
        if err.source_location != f"PO1 line {po_line_no}":
            return False

    # 3. Disambiguate same-file duplicate transaction_ids using row field values
    code = (err.error_code or "").strip().upper()
    if code == "SENDER_ID_REQUIRED" and tx.sender_id and tx.sender_id.strip():
        return False
    if code == "RECEIVER_ID_REQUIRED" and tx.receiver_id and tx.receiver_id.strip():
        return False
    if code == "PRODUCT_ID_REQUIRED" and tx.product_id and tx.product_id.strip():
        return False
    if code == "TRANSACTION_DATE_REQUIRED" and tx.transaction_date is not None:
        return False
    if code == "QUANTITY_REQUIRED" and tx.quantity is not None:
        return False
    if code == "QUANTITY_MUST_BE_POSITIVE" and tx.quantity is not None and tx.quantity > 0:
        return False
    if code == "SAME_SENDER_AND_RECEIVER":
        s = (tx.sender_id or "").strip().upper()
        r = (tx.receiver_id or "").strip().upper()
        if not s or not r or s != r:
            return False

    return True
