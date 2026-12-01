"""
app/validators/engine.py
────────────────────────
Core Transaction Validation Engine executing modular rules against normalized
CommonTransaction records.
"""
from typing import List, Optional, Sequence, Tuple

from app.schemas.transaction import CommonTransaction
from app.schemas.validation import (
    RunValidationStatus,
    TransactionValidationResult,
    TransactionValidationStatus,
    ValidationIssue,
    ValidationSummary,
)
from app.validators.rules import DEFAULT_VALIDATION_RULES, ValidationRuleFn


class TransactionValidationEngine:
    """
    Reusable validation engine operating uniformly across XML, CSV, JSON,
    and ANSI X12 EDI 850 normalized transactions.
    """

    def __init__(self, rules: Optional[Sequence[ValidationRuleFn]] = None) -> None:
        self._rules: List[ValidationRuleFn] = list(rules or DEFAULT_VALIDATION_RULES)

    def validate_transaction(self, tx: CommonTransaction) -> TransactionValidationResult:
        """Executes all configured rules for a single CommonTransaction."""
        issues: List[ValidationIssue] = []
        for rule in self._rules:
            rule_issues = rule(tx)
            if rule_issues:
                issues.extend(rule_issues)

        error_count = sum(1 for issue in issues if issue.severity == "ERROR")
        warning_count = sum(1 for issue in issues if issue.severity == "WARNING")

        if error_count > 0:
            tx_status: TransactionValidationStatus = "INVALID"
        elif warning_count > 0:
            tx_status = "WARNING"
        else:
            tx_status = "VALID"

        tx_id_clean = (
            str(tx.transaction_id).strip()
            if isinstance(tx.transaction_id, str) and tx.transaction_id.strip()
            else None
        )

        return TransactionValidationResult(
            transaction_id=tx_id_clean,
            status=tx_status,
            source_location=tx.source_location,
            error_count=error_count,
            warning_count=warning_count,
            issues=issues,
            transaction=tx,
        )

    def validate_transactions(
        self,
        transactions: Sequence[CommonTransaction],
    ) -> Tuple[List[TransactionValidationResult], ValidationSummary, RunValidationStatus]:
        """
        Validates a sequence of CommonTransaction records independently.

        Returns (per_transaction_results, aggregated_summary, overall_run_status).
        Summary counts are mutually exclusive:
          valid_transactions + invalid_transactions + warning_transactions == total_transactions
        """
        results: List[TransactionValidationResult] = [
            self.validate_transaction(tx) for tx in transactions
        ]

        total_transactions = len(results)
        valid_transactions = sum(1 for r in results if r.status == "VALID")
        invalid_transactions = sum(1 for r in results if r.status == "INVALID")
        warning_transactions = sum(1 for r in results if r.status == "WARNING")
        total_errors = sum(r.error_count for r in results)
        total_warnings = sum(r.warning_count for r in results)

        summary = ValidationSummary(
            total_transactions=total_transactions,
            valid_transactions=valid_transactions,
            invalid_transactions=invalid_transactions,
            warning_transactions=warning_transactions,
            total_errors=total_errors,
            total_warnings=total_warnings,
        )

        if invalid_transactions > 0 or total_transactions == 0:
            run_status: RunValidationStatus = "FAILED"
        elif warning_transactions > 0:
            run_status = "WARNINGS"
        else:
            run_status = "PASSED"

        return results, summary, run_status


# Shared singleton engine instance
validation_engine = TransactionValidationEngine()
