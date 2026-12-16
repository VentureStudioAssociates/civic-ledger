"""Strict CSV ledger loading, validation, and integer-cent normalization."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
import hashlib
import io
from pathlib import Path
import re
import unicodedata

from civic_ledger.config import AuditPolicy

REQUIRED_COLUMNS: tuple[str, ...] = (
    "date",
    "transaction_id",
    "vendor",
    "invoice_id",
    "amount",
    "category",
    "fund",
    "payment_method",
    "approval_id",
    "project_id",
)
OPTIONAL_COLUMNS: tuple[str, ...] = (
    "description",
    "entered_by",
    "approved_by",
    "bank_account_changed_date",
)
ALLOWED_COLUMNS: frozenset[str] = frozenset(REQUIRED_COLUMNS + OPTIONAL_COLUMNS)

VALID_FUNDS: frozenset[str] = frozenset({"operating", "reserve"})
VALID_PAYMENT_METHODS: frozenset[str] = frozenset({"check", "ach", "card", "transfer", "cash"})

_AMOUNT_RE = re.compile(r"^-?\d+\.\d{2}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class LedgerValidationError(ValueError):
    """Raised when a ledger CSV violates the schema or data contract."""


@dataclass(frozen=True)
class Transaction:
    row_number: int
    date: date
    date_raw: str
    transaction_id: str
    vendor: str
    vendor_norm: str
    invoice_id: str
    invoice_id_norm: str
    amount_cents: int
    category: str
    fund: str
    payment_method: str
    approval_id: str
    project_id: str
    project_id_norm: str
    description: str
    entered_by: str = ""
    entered_by_norm: str = ""
    approved_by: str = ""
    approved_by_norm: str = ""
    bank_account_changed_date: date | None = None
    bank_account_changed_date_raw: str = ""


@dataclass(frozen=True)
class LoadedLedger:
    transactions: tuple[Transaction, ...]
    ledger_sha256: str
    available_columns: frozenset[str] = frozenset()


def normalize_key(value: str) -> str:
    """Normalize text for deterministic matching while preserving raw evidence."""
    normalized = unicodedata.normalize("NFKC", value).casefold().strip()
    return " ".join(normalized.split())


def parse_amount_cents(raw: str, row_number: int) -> int:
    """Parse a USD decimal string with exactly two decimal places into integer cents."""
    cleaned = raw.strip()
    if not _AMOUNT_RE.match(cleaned):
        raise LedgerValidationError(
            f"Row {row_number}: invalid amount {raw!r}; expected exact two-decimal format (e.g. 1250.00)"
        )
    try:
        dec = Decimal(cleaned)
    except InvalidOperation as exc:
        raise LedgerValidationError(f"Row {row_number}: unparseable amount {raw!r}") from exc
    return int(dec * 100)


def format_cents(cents: int) -> str:
    """Format integer cents as a USD currency string."""
    sign = "-" if cents < 0 else ""
    abs_cents = abs(cents)
    dollars, rem = divmod(abs_cents, 100)
    return f"{sign}${dollars:,}.{rem:02d}"


def load_ledger(path: Path, policy: AuditPolicy) -> LoadedLedger:
    """Load, validate, and hash a canonical Civic Ledger CSV file."""
    if not path.is_file():
        raise LedgerValidationError(f"Ledger file not found: {path}")

    raw_bytes = path.read_bytes()
    ledger_sha256 = hashlib.sha256(raw_bytes).hexdigest()

    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise LedgerValidationError(f"Ledger must be valid UTF-8: {exc}") from exc

    # Reject embedded newlines inside CSV fields so physical line numbers match logical rows.
    physical_lines = text.splitlines()
    if not physical_lines:
        raise LedgerValidationError("Ledger CSV is empty")

    reader = csv.reader(io.StringIO(text, newline=""))
    rows = list(reader)
    if not rows:
        raise LedgerValidationError("Ledger CSV has no header")

    if len(rows) != len(physical_lines):
        raise LedgerValidationError(
            "Ledger CSV contains embedded newlines inside fields; one transaction per physical line is required"
        )

    header = [col.strip() for col in rows[0]]
    if len(header) != len(set(header)):
        raise LedgerValidationError(f"Ledger CSV contains duplicate header columns: {header}")

    missing = [col for col in REQUIRED_COLUMNS if col not in header]
    if missing:
        raise LedgerValidationError(f"Ledger CSV missing required columns: {missing}")

    unknown = [col for col in header if col not in ALLOWED_COLUMNS]
    if unknown:
        raise LedgerValidationError(f"Ledger CSV contains unsupported columns: {unknown}")

    col_idx = {col: i for i, col in enumerate(header)}
    has_description = "description" in col_idx
    has_entered_by = "entered_by" in col_idx
    has_approved_by = "approved_by" in col_idx
    has_bank_changed = "bank_account_changed_date" in col_idx

    transactions: list[Transaction] = []
    seen_tx_ids: set[str] = set()

    for line_no, raw_row in enumerate(rows[1:], start=2):
        if len(raw_row) != len(header):
            raise LedgerValidationError(
                f"Row {line_no}: expected {len(header)} columns, found {len(raw_row)}"
            )

        def get(col: str) -> str:
            return raw_row[col_idx[col]].strip()

        date_raw = get("date")
        if not _DATE_RE.match(date_raw):
            raise LedgerValidationError(
                f"Row {line_no}: invalid date {date_raw!r}; expected ISO YYYY-MM-DD"
            )
        try:
            tx_date = date.fromisoformat(date_raw)
        except ValueError as exc:
            raise LedgerValidationError(f"Row {line_no}: invalid calendar date {date_raw!r}") from exc

        tx_id = get("transaction_id")
        if not tx_id:
            raise LedgerValidationError(f"Row {line_no}: transaction_id is required")
        if tx_id in seen_tx_ids:
            raise LedgerValidationError(f"Row {line_no}: duplicate transaction_id {tx_id!r}")
        seen_tx_ids.add(tx_id)

        vendor = get("vendor")
        if not vendor:
            raise LedgerValidationError(f"Row {line_no}: vendor is required")

        invoice_id = get("invoice_id")
        amount_cents = parse_amount_cents(get("amount"), line_no)

        category = get("category")
        if category not in policy.categories:
            raise LedgerValidationError(
                f"Row {line_no}: unknown category {category!r}; allowed: {sorted(policy.categories)}"
            )

        fund = get("fund")
        if fund not in policy.funds:
            raise LedgerValidationError(
                f"Row {line_no}: invalid fund {fund!r}; expected one of {sorted(policy.funds)}"
            )

        payment_method = get("payment_method")
        if payment_method not in VALID_PAYMENT_METHODS:
            raise LedgerValidationError(
                f"Row {line_no}: invalid payment_method {payment_method!r}; "
                f"expected one of {sorted(VALID_PAYMENT_METHODS)}"
            )

        approval_id = get("approval_id")
        project_id = get("project_id")
        description = get("description") if has_description else ""
        entered_by = get("entered_by") if has_entered_by else ""
        approved_by = get("approved_by") if has_approved_by else ""
        bank_changed_raw = get("bank_account_changed_date") if has_bank_changed else ""
        bank_changed_date: date | None = None
        if bank_changed_raw:
            if not _DATE_RE.match(bank_changed_raw):
                raise LedgerValidationError(
                    f"Row {line_no}: invalid bank_account_changed_date {bank_changed_raw!r}; "
                    "expected ISO YYYY-MM-DD"
                )
            try:
                bank_changed_date = date.fromisoformat(bank_changed_raw)
            except ValueError as exc:
                raise LedgerValidationError(
                    f"Row {line_no}: invalid calendar bank_account_changed_date {bank_changed_raw!r}"
                ) from exc

        transactions.append(
            Transaction(
                row_number=line_no,
                date=tx_date,
                date_raw=date_raw,
                transaction_id=tx_id,
                vendor=vendor,
                vendor_norm=normalize_key(vendor),
                invoice_id=invoice_id,
                invoice_id_norm=normalize_key(invoice_id),
                amount_cents=amount_cents,
                category=category,
                fund=fund,
                payment_method=payment_method,
                approval_id=approval_id,
                project_id=project_id,
                project_id_norm=normalize_key(project_id),
                description=description,
                entered_by=entered_by,
                entered_by_norm=normalize_key(entered_by),
                approved_by=approved_by,
                approved_by_norm=normalize_key(approved_by),
                bank_account_changed_date=bank_changed_date,
                bank_account_changed_date_raw=bank_changed_raw,
            )
        )

    return LoadedLedger(
        transactions=tuple(transactions),
        ledger_sha256=ledger_sha256,
        available_columns=frozenset(header),
    )
