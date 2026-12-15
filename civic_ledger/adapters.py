"""CSV normalization adapters for QuickBooks Online and AppFolio HOA exports."""

from __future__ import annotations

import csv
from datetime import datetime
from decimal import Decimal, InvalidOperation
import io
from pathlib import Path
import re

from civic_ledger.ledger import REQUIRED_COLUMNS, OPTIONAL_COLUMNS

CANONICAL_HEADER: tuple[str, ...] = REQUIRED_COLUMNS + OPTIONAL_COLUMNS
SUPPORTED_PROFILES: frozenset[str] = frozenset({"quickbooks", "appfolio"})

_CATEGORY_KEYWORDS: tuple[tuple[str, str], ...] = (
    ("management", "management_fee"),
    ("landscap", "landscaping"),
    ("grounds", "landscaping"),
    ("lawn", "landscaping"),
    ("utilit", "utilities"),
    ("electric", "utilities"),
    ("water", "utilities"),
    ("power", "utilities"),
    ("insur", "insurance"),
    ("reserve study", "reserve_study"),
    ("capital replacement", "capital_replacement"),
    ("roof replacement", "capital_replacement"),
    ("capital repair", "capital_repair"),
    ("paving", "capital_repair"),
    ("transfer", "internal_transfer"),
    ("legal", "legal_accounting"),
    ("audit", "legal_accounting"),
    ("accounting", "legal_accounting"),
    ("dues", "hoa_dues"),
    ("assessment", "hoa_dues"),
    ("admin", "administrative"),
    ("office", "administrative"),
    ("postage", "administrative"),
    ("maint", "general_maintenance"),
    ("repair", "general_maintenance"),
)

_APPROVAL_RE = re.compile(r"\b(BD-\d{4}-\d+|APR-[A-Za-z0-9-]+)\b")
_PROJECT_RE = re.compile(r"\b(PRJ-[A-Za-z0-9-]+)\b")


class AdapterError(ValueError):
    """Raised when an external CSV export cannot be normalized."""


def _parse_flexible_date(raw: str, row_no: int) -> str:
    cleaned = raw.strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y"):
        try:
            return datetime.strptime(cleaned, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    raise AdapterError(f"Row {row_no}: unsupported date format {raw!r}")


def _parse_money(raw: str, row_no: int) -> Decimal:
    cleaned = raw.strip().replace("$", "").replace(",", "")
    if not cleaned:
        return Decimal("0.00")
    if cleaned.startswith("(") and cleaned.endswith(")"):
        cleaned = "-" + cleaned[1:-1]
    try:
        return Decimal(cleaned).quantize(Decimal("0.01"))
    except InvalidOperation as exc:
        raise AdapterError(f"Row {row_no}: invalid monetary value {raw!r}") from exc


def _map_category(account_text: str, memo_text: str) -> str:
    # Always prioritize explicit Chart of Accounts / GL account classification over memo text.
    acct_low = account_text.casefold()
    for keyword, category in _CATEGORY_KEYWORDS:
        if keyword in acct_low:
            return category
    memo_low = memo_text.casefold()
    for keyword, category in _CATEGORY_KEYWORDS:
        if keyword in memo_low:
            return category
    return "general_maintenance"


def _map_fund(fund_text: str, account_text: str) -> str:
    combined = f"{fund_text} {account_text}".casefold()
    if "reserve" in combined:
        return "reserve"
    return "operating"


def _map_payment_method(tx_type: str) -> str:
    low = tx_type.casefold()
    if "check" in low:
        return "check"
    if "ach" in low or "e-payment" in low or "epayment" in low or "electronic" in low:
        return "ach"
    if "card" in low or "credit" in low:
        return "card"
    if "transfer" in low:
        return "transfer"
    if "cash" in low:
        return "cash"
    return "ach"


def _extract_tag(pattern: re.Pattern[str], text: str) -> str:
    match = pattern.search(text)
    return match.group(1) if match else ""


def normalize_export(input_path: Path, output_path: Path, profile: str) -> int:
    """Normalize a QuickBooks Online or AppFolio HOA CSV export to canonical schema.

    Returns the number of normalized transaction rows written.
    """
    if profile not in SUPPORTED_PROFILES:
        raise AdapterError(
            f"Unsupported profile {profile!r}; expected one of {sorted(SUPPORTED_PROFILES)}"
        )
    if not input_path.is_file():
        raise AdapterError(f"Input file not found: {input_path}")

    text = input_path.read_text(encoding="utf-8-sig")
    reader = csv.DictReader(io.StringIO(text, newline=""))
    if not reader.fieldnames:
        raise AdapterError("Input CSV has no header")

    fields = {f.strip(): f for f in reader.fieldnames if f is not None}

    def col(row: dict[str, str], *candidates: str) -> str:
        for cand in candidates:
            actual = fields.get(cand)
            if actual is not None:
                return (row.get(actual) or "").strip()
        return ""

    out_rows: list[dict[str, str]] = []
    prefix = "QB" if profile == "quickbooks" else "AF"

    for idx, row in enumerate(reader, start=1):
        row_no = idx + 1
        date_raw = col(row, "Date")
        if not date_raw:
            continue  # Skip blank or subtotal rows common in accounting exports

        iso_date = _parse_flexible_date(date_raw, row_no)

        if profile == "quickbooks":
            vendor = col(row, "Name", "Payee", "Vendor")
            if not vendor:
                raise AdapterError(f"Row {row_no}: missing Name/Vendor column value")
            invoice_id = col(row, "Num", "No.", "Ref No.")
            account = col(row, "Account", "Split")
            memo = col(row, "Memo/Description", "Memo", "Description")
            tx_type = col(row, "Transaction Type", "Type")
            fund_hint = col(row, "Class", "Fund", "Account")
            raw_amt = _parse_money(col(row, "Amount"), row_no)
            tx_low = tx_type.casefold()
            is_expense_type = any(
                tok in tx_low
                for tok in ("check", "bill", "expense", "ach", "card", "withdrawal", "e-payment", "epayment")
            )
            is_receipt_type = (not is_expense_type) and (
                "deposit" in tx_low
                or "sales receipt" in tx_low
                or "receive payment" in tx_low
                or tx_low == "payment"
                or "customer payment" in tx_low
            )
            # Normalize so positive = expense/disbursement and negative = receipt/inflow.
            if is_receipt_type or (
                not is_expense_type
                and raw_amt > 0
                and any(tok in f"{account} {memo}".casefold() for tok in ("dues", "assessment", "income", "revenue"))
            ):
                amount = -abs(raw_amt)
            else:
                amount = abs(raw_amt) if raw_amt < 0 else raw_amt
        else:
            vendor = col(row, "Payee / Payer", "Payee", "Vendor")
            if not vendor:
                raise AdapterError(f"Row {row_no}: missing Payee / Payer column value")
            invoice_id = col(row, "Reference", "Num / Reference", "Invoice")
            account = col(row, "Account", "GL Account")
            memo = col(row, "Description / Memo", "Memo / Description", "Description")
            tx_type = col(row, "Transaction Type", "Type")
            fund_hint = col(row, "Class / Fund", "Fund", "Bank Account")
            debit_str = col(row, "Debit")
            credit_str = col(row, "Credit")
            amt_str = col(row, "Amount")
            if debit_str or credit_str:
                debit = _parse_money(debit_str, row_no)
                credit = _parse_money(credit_str, row_no)
                amount = debit - credit
            elif amt_str:
                amount = _parse_money(amt_str, row_no)
            else:
                raise AdapterError(f"Row {row_no}: missing Amount or Debit/Credit columns")

        category = _map_category(account, memo)
        fund = _map_fund(fund_hint, account)
        payment_method = _map_payment_method(tx_type)
        approval_id = col(row, "Approval ID", "Approved By") or _extract_tag(_APPROVAL_RE, memo)
        project_id = col(row, "Project ID", "Project") or _extract_tag(_PROJECT_RE, memo)
        clean_desc = " ".join(memo.splitlines()).strip()

        out_rows.append(
            {
                "date": iso_date,
                "transaction_id": f"{prefix}{idx:04d}",
                "vendor": vendor,
                "invoice_id": invoice_id,
                "amount": f"{amount:.2f}",
                "category": category,
                "fund": fund,
                "payment_method": payment_method,
                "approval_id": approval_id,
                "project_id": project_id,
                "description": clean_desc,
            }
        )

    if not out_rows:
        raise AdapterError("No transaction rows found to normalize")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(CANONICAL_HEADER))
        writer.writeheader()
        writer.writerows(out_rows)

    return len(out_rows)
