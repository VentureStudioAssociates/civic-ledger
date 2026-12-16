"""Trustworthy CSV ingestion, profile auto-detection, TOML overrides, and verification receipts."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import hashlib
import io
import json
from pathlib import Path
import re
import tomllib

from civic_ledger.config import AuditPolicy
from civic_ledger.ledger import (
    LoadedLedger,
    OPTIONAL_COLUMNS,
    REQUIRED_COLUMNS,
    Transaction,
    format_cents,
    load_ledger,
    normalize_key,
)

CANONICAL_HEADER: tuple[str, ...] = REQUIRED_COLUMNS + ("description",)
SUPPORTED_PROFILES: frozenset[str] = frozenset({"quickbooks", "appfolio"})
AUDIT_PROFILES: frozenset[str] = frozenset({"auto", "canonical", "quickbooks", "appfolio"})

_ALLOWED_MAPPING_SECTIONS: frozenset[str] = frozenset({"mapping", "columns", "categories", "funds"})
_ALLOWED_COLUMN_TARGETS: frozenset[str] = frozenset(
    {
        "date",
        "vendor",
        "invoice_id",
        "amount",
        "debit",
        "credit",
        "account",
        "fund",
        "description",
        "transaction_type",
        "approval_id",
        "project_id",
    }
)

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
_SUBTOTAL_RE = re.compile(r"\A\s*(?:total|subtotal|grand total)(?:\s*:|\s+for\b.*)?\s*\Z", re.IGNORECASE)


class AdapterError(ValueError):
    """Raised when an external CSV export or mapping TOML violates the ingestion contract."""


@dataclass(frozen=True)
class MappingOverride:
    profile: str | None
    columns: dict[str, str]  # target_field -> source_column_name
    categories: dict[str, str]  # normalized source account -> policy category
    funds: dict[str, str]  # normalized source fund -> policy fund
    mapping_sha256: str


@dataclass(frozen=True)
class ImportReceipt:
    profile: str
    source_sha256: str
    canonical_sha256: str
    mapping_sha256: str | None
    source_records: int
    accepted_records: int
    excluded_records: int
    excluded_rows: tuple[dict, ...]
    column_mappings: tuple[dict, ...]
    category_classifications: tuple[dict, ...]
    expense_count: int
    expense_total_cents: int
    receipt_count: int
    receipt_total_cents: int

    def to_dict(self) -> dict:
        return {
            "receipt_schema_version": "0.2",
            "profile": self.profile,
            "source_sha256": self.source_sha256,
            "canonical_sha256": self.canonical_sha256,
            "mapping_sha256": self.mapping_sha256,
            "source_records": self.source_records,
            "accepted_records": self.accepted_records,
            "excluded_records": self.excluded_records,
            "excluded_rows": list(self.excluded_rows),
            "column_mappings": list(self.column_mappings),
            "category_classifications": list(self.category_classifications),
            "expense_count": self.expense_count,
            "expense_total_cents": self.expense_total_cents,
            "receipt_count": self.receipt_count,
            "receipt_total_cents": self.receipt_total_cents,
        }


def load_mapping_override(path: Path, policy: AuditPolicy) -> MappingOverride:
    """Load and strictly validate a declarative TOML mapping override file."""
    if not path.is_file():
        raise AdapterError(f"Mapping file not found: {path}")

    raw_bytes = path.read_bytes()
    mapping_sha256 = hashlib.sha256(raw_bytes).hexdigest()

    try:
        data = tomllib.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise AdapterError(f"Invalid TOML in mapping file {path}: {exc}") from exc

    unknown_sections = sorted(set(data.keys()) - _ALLOWED_MAPPING_SECTIONS)
    if unknown_sections:
        raise AdapterError(
            f"Mapping file contains unsupported sections: {unknown_sections} "
            f"(allowed: {sorted(_ALLOWED_MAPPING_SECTIONS)})"
        )

    profile: str | None = None
    if "mapping" in data:
        sec = data["mapping"]
        if not isinstance(sec, dict):
            raise AdapterError("Mapping [mapping] must be a table")
        unknown_m = sorted(set(sec.keys()) - {"profile"})
        if unknown_m:
            raise AdapterError(f"Mapping [mapping] has unsupported keys: {unknown_m}")
        if "profile" in sec:
            p_val = sec["profile"]
            if not isinstance(p_val, str) or p_val.strip() not in SUPPORTED_PROFILES:
                raise AdapterError(
                    f"Mapping [mapping].profile must be one of {sorted(SUPPORTED_PROFILES)}"
                )
            profile = p_val.strip()

    columns: dict[str, str] = {}
    if "columns" in data:
        sec = data["columns"]
        if not isinstance(sec, dict):
            raise AdapterError("Mapping [columns] must be a table")
        seen_src: set[str] = set()
        for target, src_col in sec.items():
            if target not in _ALLOWED_COLUMN_TARGETS:
                raise AdapterError(
                    f"Mapping [columns] target {target!r} is unsupported "
                    f"(allowed: {sorted(_ALLOWED_COLUMN_TARGETS)})"
                )
            if not isinstance(src_col, str) or not src_col.strip():
                raise AdapterError(f"Mapping [columns].{target} must be a non-empty string")
            cleaned = src_col.strip()
            if cleaned in seen_src:
                raise AdapterError(f"Mapping [columns] assigns source column {cleaned!r} twice")
            seen_src.add(cleaned)
            columns[target] = cleaned

    categories: dict[str, str] = {}
    if "categories" in data:
        sec = data["categories"]
        if not isinstance(sec, dict):
            raise AdapterError("Mapping [categories] must be a table")
        for acct_label, cat in sec.items():
            if not isinstance(cat, str) or cat.strip() not in policy.categories:
                raise AdapterError(
                    f"Mapping [categories] maps {acct_label!r} to unknown policy category {cat!r}"
                )
            categories[normalize_key(acct_label)] = cat.strip()

    funds: dict[str, str] = {}
    if "funds" in data:
        sec = data["funds"]
        if not isinstance(sec, dict):
            raise AdapterError("Mapping [funds] must be a table")
        for fund_label, fund in sec.items():
            if not isinstance(fund, str) or fund.strip() not in policy.funds:
                raise AdapterError(
                    f"Mapping [funds] maps {fund_label!r} to unknown policy fund {fund!r}"
                )
            funds[normalize_key(fund_label)] = fund.strip()

    return MappingOverride(
        profile=profile,
        columns=columns,
        categories=categories,
        funds=funds,
        mapping_sha256=mapping_sha256,
    )


def detect_profile(header: list[str]) -> str:
    """Unambiguously detect CSV format from header columns; fail closed on ambiguity."""
    hset = set(header)
    matches: list[str] = []

    if set(REQUIRED_COLUMNS).issubset(hset):
        matches.append("canonical")
    if "Date" in hset and ("Payee / Payer" in hset or ("Debit" in hset and "Credit" in hset) or "Class / Fund" in hset):
        matches.append("appfolio")
    if "Date" in hset and "Amount" in hset and ("Name" in hset or "Memo/Description" in hset) and "Debit" not in hset:
        matches.append("quickbooks")

    if len(matches) == 1:
        return matches[0]
    if len(matches) == 0:
        raise AdapterError(
            "Unable to auto-detect CSV profile from header. Supply --profile quickbooks|appfolio "
            "or --mapping <file.toml>."
        )
    raise AdapterError(
        f"Ambiguous CSV header matches multiple profiles ({matches}); supply --profile explicitly."
    )


def _parse_flexible_date(raw: str, row_no: int) -> tuple[date, str]:
    cleaned = raw.strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y"):
        try:
            dt = datetime.strptime(cleaned, fmt).date()
            return dt, dt.isoformat()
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


def _resolve_category(
    account_text: str,
    memo_text: str,
    policy: AuditPolicy,
    override: MappingOverride | None,
    row_no: int,
) -> tuple[str, str]:
    acct_norm = normalize_key(account_text)
    if override and acct_norm in override.categories:
        return override.categories[acct_norm], "override"

    if account_text.strip():
        acct_low = account_text.casefold()
        for keyword, category in _CATEGORY_KEYWORDS:
            if keyword in acct_low and category in policy.categories:
                return category, "account_keyword"
        raise AdapterError(
            f"Row {row_no}: unresolved category for account {account_text!r}. "
            f"Add an explicit entry under [categories] in a --mapping TOML file."
        )

    memo_low = memo_text.casefold()
    for keyword, category in _CATEGORY_KEYWORDS:
        if keyword in memo_low and category in policy.categories:
            return category, "memo_keyword"

    raise AdapterError(
        f"Row {row_no}: unresolved category for blank account (memo: {memo_text!r}). "
        f"Add an explicit entry under [categories] in a --mapping TOML file."
    )


def _match_fund_token(text: str, policy: AuditPolicy) -> str | None:
    low = text.casefold()
    for f_name in sorted(policy.funds, key=len, reverse=True):
        for variant in (f_name, f_name.replace("_", " ")):
            if re.search(rf"(?<![a-z0-9_]){re.escape(variant)}(?![a-z0-9_])", low):
                return f_name
    return None


def _resolve_fund(
    fund_text: str,
    account_text: str,
    policy: AuditPolicy,
    override: MappingOverride | None,
    row_no: int,
) -> str:
    if fund_text.strip():
        norm_fund = normalize_key(fund_text)
        if override and norm_fund in override.funds:
            return override.funds[norm_fund]
        matched = _match_fund_token(fund_text, policy)
        if matched is not None:
            return matched
        raise AdapterError(
            f"Row {row_no}: unresolved fund {fund_text!r} (allowed policy funds: {sorted(policy.funds)}). "
            f"Add an explicit entry under [funds] in a --mapping TOML file."
        )

    if account_text.strip():
        norm_acct = normalize_key(account_text)
        if override and norm_acct in override.funds:
            return override.funds[norm_acct]
        matched = _match_fund_token(account_text, policy)
        if matched is not None:
            return matched

    if "operating" in policy.funds:
        return "operating"

    raise AdapterError(
        f"Row {row_no}: unresolved fund (blank fund column; allowed policy funds: {sorted(policy.funds)}). "
        f"Add an explicit entry under [funds] in a --mapping TOML file."
    )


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


def _build_canonical_csv_bytes(txs: tuple[Transaction, ...]) -> bytes:
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=list(CANONICAL_HEADER))
    writer.writeheader()
    for tx in txs:
        writer.writerow(
            {
                "date": tx.date_raw,
                "transaction_id": tx.transaction_id,
                "vendor": tx.vendor,
                "invoice_id": tx.invoice_id,
                "amount": f"{tx.amount_cents / 100:.2f}",
                "category": tx.category,
                "fund": tx.fund,
                "payment_method": tx.payment_method,
                "approval_id": tx.approval_id,
                "project_id": tx.project_id,
                "description": tx.description,
            }
        )
    return buf.getvalue().encode("utf-8")


def ingest_ledger(
    input_path: Path,
    policy: AuditPolicy,
    profile: str = "auto",
    mapping_path: Path | None = None,
) -> tuple[LoadedLedger, ImportReceipt]:
    """Ingest a canonical, QuickBooks, or AppFolio CSV into validated transactions + receipt.

    Preserves exact physical source CSV line numbers and fails closed on silent-loss hazards.
    """
    if profile not in AUDIT_PROFILES:
        raise AdapterError(
            f"Unsupported profile {profile!r}; expected one of {sorted(AUDIT_PROFILES)}"
        )
    if not input_path.is_file():
        raise AdapterError(f"Input file not found: {input_path}")

    override = load_mapping_override(mapping_path, policy) if mapping_path else None
    raw_bytes = input_path.read_bytes()
    source_sha256 = hashlib.sha256(raw_bytes).hexdigest()

    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise AdapterError(f"Input CSV must be valid UTF-8: {exc}") from exc

    physical_lines = text.splitlines()
    if not physical_lines:
        raise AdapterError("Input CSV is empty")

    rows = list(csv.reader(io.StringIO(text, newline="")))
    if not rows:
        raise AdapterError("Input CSV has no header")
    if len(rows) != len(physical_lines):
        raise AdapterError(
            "Input CSV contains embedded newlines inside fields; one record per physical line is required"
        )

    header = [col.strip() for col in rows[0]]
    if len(header) != len(set(header)):
        raise AdapterError(f"Input CSV contains duplicate header columns: {header}")

    effective_profile = profile
    if effective_profile == "auto":
        effective_profile = override.profile if (override and override.profile) else detect_profile(header)
    elif override and override.profile and override.profile != effective_profile:
        raise AdapterError(
            f"Conflicting profiles: CLI --profile={effective_profile!r} vs mapping profile={override.profile!r}"
        )

    if effective_profile == "canonical":
        if override is not None:
            raise AdapterError("--mapping overrides are only supported for external accounting profiles")
        loaded = load_ledger(input_path, policy)
        expenses = [t for t in loaded.transactions if t.amount_cents > 0]
        receipts = [t for t in loaded.transactions if t.amount_cents < 0]
        receipt = ImportReceipt(
            profile="canonical",
            source_sha256=source_sha256,
            canonical_sha256=loaded.ledger_sha256,
            mapping_sha256=None,
            source_records=len(loaded.transactions),
            accepted_records=len(loaded.transactions),
            excluded_records=0,
            excluded_rows=(),
            column_mappings=tuple({"source_column": col, "target_field": col} for col in header),
            category_classifications=(),
            expense_count=len(expenses),
            expense_total_cents=sum(t.amount_cents for t in expenses),
            receipt_count=len(receipts),
            receipt_total_cents=sum(t.amount_cents for t in receipts),
        )
        return loaded, receipt

    col_idx = {col: idx for idx, col in enumerate(header)}

    def resolve_src_col(target: str, defaults: tuple[str, ...]) -> str | None:
        if override and target in override.columns:
            wanted = override.columns[target]
            if wanted not in col_idx:
                raise AdapterError(
                    f"Mapping [columns].{target} references missing CSV column {wanted!r}"
                )
            return wanted
        for cand in defaults:
            if cand in col_idx:
                return cand
        return None

    if effective_profile == "quickbooks":
        src_map = {
            "date": resolve_src_col("date", ("Date",)),
            "vendor": resolve_src_col("vendor", ("Name", "Payee", "Vendor")),
            "invoice_id": resolve_src_col("invoice_id", ("Num", "No.", "Ref No.")),
            "account": resolve_src_col("account", ("Account", "Split")),
            "description": resolve_src_col("description", ("Memo/Description", "Memo", "Description")),
            "transaction_type": resolve_src_col("transaction_type", ("Transaction Type", "Type")),
            "fund": resolve_src_col("fund", ("Class", "Fund")),
            "amount": resolve_src_col("amount", ("Amount",)),
            "approval_id": resolve_src_col("approval_id", ("Approval ID", "Approved By")),
            "project_id": resolve_src_col("project_id", ("Project ID", "Project")),
        }
        if not src_map["date"] or not src_map["vendor"] or not src_map["amount"]:
            raise AdapterError("QuickBooks CSV requires Date, Name/Vendor, and Amount columns")
    else:
        src_map = {
            "date": resolve_src_col("date", ("Date",)),
            "vendor": resolve_src_col("vendor", ("Payee / Payer", "Payee", "Vendor")),
            "invoice_id": resolve_src_col("invoice_id", ("Reference", "Num / Reference", "Invoice")),
            "account": resolve_src_col("account", ("Account", "GL Account")),
            "description": resolve_src_col("description", ("Description / Memo", "Memo / Description", "Description")),
            "transaction_type": resolve_src_col("transaction_type", ("Transaction Type", "Type")),
            "fund": resolve_src_col("fund", ("Class / Fund", "Fund", "Bank Account")),
            "debit": resolve_src_col("debit", ("Debit",)),
            "credit": resolve_src_col("credit", ("Credit",)),
            "amount": resolve_src_col("amount", ("Amount",)),
            "approval_id": resolve_src_col("approval_id", ("Approval ID", "Approved By")),
            "project_id": resolve_src_col("project_id", ("Project ID", "Project")),
        }
        if not src_map["date"] or not src_map["vendor"] or not (
            src_map["amount"] or (src_map["debit"] and src_map["credit"])
        ):
            raise AdapterError("AppFolio CSV requires Date, Payee / Payer, and Debit/Credit or Amount columns")

    used_by_col: dict[str, str] = {}
    for target, src_col in src_map.items():
        if src_col is not None:
            used_by_col[src_col] = target

    column_mappings = tuple(
        {"source_column": col, "target_field": used_by_col.get(col, "excluded")}
        for col in header
    )

    transactions: list[Transaction] = []
    excluded_rows: list[dict] = []
    cat_seen: dict[tuple[str, str, str], None] = {}
    prefix = "QB" if effective_profile == "quickbooks" else "AF"
    tx_counter = 0

    for line_no, raw_row in enumerate(rows[1:], start=2):
        if len(raw_row) != len(header):
            raise AdapterError(f"Row {line_no}: expected {len(header)} columns, found {len(raw_row)}")

        def val(target: str) -> str:
            sc = src_map.get(target)
            return raw_row[col_idx[sc]].strip() if sc is not None else ""

        if all(not cell.strip() for cell in raw_row):
            excluded_rows.append({"row": line_no, "reason": "blank_row"})
            continue

        date_raw = val("date")
        vendor = val("vendor")
        desc = val("description")
        if not date_raw:
            has_tx_fields = bool(val("invoice_id") or val("account") or val("transaction_type"))
            first_nonempty = next((c.strip() for c in raw_row if c.strip()), "")
            is_subtotal_label = (
                bool(_SUBTOTAL_RE.fullmatch(first_nonempty))
                or bool(_SUBTOTAL_RE.fullmatch(vendor))
                or bool(_SUBTOTAL_RE.fullmatch(desc))
            )
            if is_subtotal_label and not has_tx_fields:
                excluded_rows.append({"row": line_no, "reason": "subtotal_row"})
                continue
            raise AdapterError(
                f"Row {line_no}: missing Date on a non-subtotal transaction row (vendor={vendor!r}); "
                "refusing to silently drop transaction data"
            )

        tx_date, iso_date = _parse_flexible_date(date_raw, line_no)
        if not vendor:
            raise AdapterError(f"Row {line_no}: missing vendor/payee value")

        invoice_id = val("invoice_id")
        account = val("account")
        tx_type = val("transaction_type")
        fund_hint = val("fund")

        if effective_profile == "quickbooks":
            amt_raw = val("amount")
            if not amt_raw:
                raise AdapterError(f"Row {line_no}: missing Amount value")
            raw_amt = _parse_money(amt_raw, line_no)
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
            if is_receipt_type or (
                not is_expense_type
                and raw_amt > 0
                and any(tok in f"{account} {desc}".casefold() for tok in ("dues", "assessment", "income", "revenue"))
            ):
                amount = -abs(raw_amt)
            else:
                amount = abs(raw_amt) if raw_amt < 0 else raw_amt
        else:
            debit_str = val("debit")
            credit_str = val("credit")
            amt_str = val("amount")
            if debit_str or credit_str:
                debit = _parse_money(debit_str, line_no)
                credit = _parse_money(credit_str, line_no)
                if debit != Decimal("0.00") and credit != Decimal("0.00"):
                    raise AdapterError(
                        f"Row {line_no}: conflicting non-zero Debit ({debit}) and Credit ({credit})"
                    )
                amount = debit - credit
            elif amt_str:
                amount = _parse_money(amt_str, line_no)
            else:
                raise AdapterError(f"Row {line_no}: missing Debit/Credit or Amount value")

        category, cat_basis = _resolve_category(account, desc, policy, override, line_no)
        fund = _resolve_fund(fund_hint, account, policy, override, line_no)
        payment_method = _map_payment_method(tx_type)
        approval_id = val("approval_id") or _extract_tag(_APPROVAL_RE, desc)
        project_id = val("project_id") or _extract_tag(_PROJECT_RE, desc)
        clean_desc = " ".join(desc.splitlines()).strip()

        cat_seen[(account or "(blank)", category, cat_basis)] = None
        tx_counter += 1
        tx_id = f"{prefix}{tx_counter:04d}"

        transactions.append(
            Transaction(
                row_number=line_no,
                date=tx_date,
                date_raw=iso_date,
                transaction_id=tx_id,
                vendor=vendor,
                vendor_norm=normalize_key(vendor),
                invoice_id=invoice_id,
                invoice_id_norm=normalize_key(invoice_id),
                amount_cents=int(amount * 100),
                category=category,
                fund=fund,
                payment_method=payment_method,
                approval_id=approval_id,
                project_id=project_id,
                project_id_norm=normalize_key(project_id),
                description=clean_desc,
            )
        )

    if not transactions:
        raise AdapterError("No transaction rows found to ingest")

    tx_tuple = tuple(transactions)
    canonical_bytes = _build_canonical_csv_bytes(tx_tuple)
    canonical_sha256 = hashlib.sha256(canonical_bytes).hexdigest()

    expenses = [t for t in tx_tuple if t.amount_cents > 0]
    receipts = [t for t in tx_tuple if t.amount_cents < 0]

    receipt = ImportReceipt(
        profile=effective_profile,
        source_sha256=source_sha256,
        canonical_sha256=canonical_sha256,
        mapping_sha256=override.mapping_sha256 if override else None,
        source_records=len(rows) - 1,
        accepted_records=len(tx_tuple),
        excluded_records=len(excluded_rows),
        excluded_rows=tuple(excluded_rows),
        column_mappings=column_mappings,
        category_classifications=tuple(
            {"source_account": acct, "category": cat, "basis": basis}
            for (acct, cat, basis) in sorted(cat_seen.keys())
        ),
        expense_count=len(expenses),
        expense_total_cents=sum(t.amount_cents for t in expenses),
        receipt_count=len(receipts),
        receipt_total_cents=sum(t.amount_cents for t in receipts),
    )

    loaded = LoadedLedger(transactions=tx_tuple, ledger_sha256=source_sha256)
    return loaded, receipt


def normalize_export(
    input_path: Path,
    output_path: Path,
    profile: str,
    policy: AuditPolicy | None = None,
    mapping_path: Path | None = None,
) -> int:
    """Normalize a QuickBooks Online or AppFolio HOA CSV export to canonical schema."""
    if profile not in SUPPORTED_PROFILES:
        raise AdapterError(
            f"Unsupported profile {profile!r}; expected one of {sorted(SUPPORTED_PROFILES)}"
        )
    if policy is None:
        from civic_ledger.config import load_policy

        default_policy = Path(__file__).resolve().parent.parent / "rules" / "default.toml"
        policy = load_policy(default_policy)

    loaded, _receipt = ingest_ledger(
        input_path=input_path,
        policy=policy,
        profile=profile,
        mapping_path=mapping_path,
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(_build_canonical_csv_bytes(loaded.transactions))
    return len(loaded.transactions)


def format_dry_run_summary(receipt: ImportReceipt) -> str:
    """Format a plain-English import verification summary for `--dry-run`."""
    lines = [
        f"Detected profile    {receipt.profile}",
        f"Source records      {receipt.source_records}",
        f"Accepted records    {receipt.accepted_records}",
        f"Excluded records    {receipt.excluded_records}",
        f"Expenses            {receipt.expense_count} ({format_cents(receipt.expense_total_cents)})",
        f"Receipts            {receipt.receipt_count} ({format_cents(receipt.receipt_total_cents)})",
        f"Source SHA-256      {receipt.source_sha256[:16]}...",
        "",
        "Column mappings:",
    ]
    for cm in receipt.column_mappings:
        lines.append(f"  {cm['source_column']:<22} -> {cm['target_field']}")
    if receipt.category_classifications:
        lines.append("")
        lines.append("Account classifications:")
        for cc in receipt.category_classifications:
            lines.append(f"  {cc['source_account']:<26} -> {cc['category']} ({cc['basis']})")
    if receipt.excluded_rows:
        lines.append("")
        lines.append("Excluded rows:")
        for ex in receipt.excluded_rows:
            lines.append(f"  CSV line {ex['row']}: {ex['reason']}")
    lines.append("")
    lines.append("Ready to audit.")
    return "\n".join(lines)


def render_import_receipt_json(receipt: ImportReceipt) -> str:
    """Serialize an ImportReceipt deterministically."""
    return json.dumps(receipt.to_dict(), indent=2, ensure_ascii=False) + "\n"
