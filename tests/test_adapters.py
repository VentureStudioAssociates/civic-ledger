"""Tests for QuickBooks Online and AppFolio HOA CSV normalization adapters."""

from pathlib import Path
import json
import pytest

from civic_ledger.adapters import AdapterError, ingest_ledger, normalize_export
from civic_ledger.cli import main
from civic_ledger.config import load_policy
from civic_ledger.ledger import load_ledger
from civic_ledger.rules import run_audit

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_POLICY = load_policy(REPO_ROOT / "rules" / "default.toml")


def test_quickbooks_sample_normalizes_and_audits(tmp_path: Path) -> None:
    src = REPO_ROOT / "examples" / "adapters" / "quickbooks_sample.csv"
    out = tmp_path / "qb_canonical.csv"
    count = normalize_export(src, out, profile="quickbooks")
    assert count == 7

    ledger = load_ledger(out, DEFAULT_POLICY)
    result = run_audit(ledger, DEFAULT_POLICY)
    rule_ids = {f.rule_id for f in result.findings}
    assert rule_ids == {"DUP_INVOICE", "SPLIT_THRESHOLD", "MISSING_APPROVAL"}


def test_appfolio_sample_normalizes_and_audits(tmp_path: Path) -> None:
    src = REPO_ROOT / "examples" / "adapters" / "appfolio_sample.csv"
    out = tmp_path / "af_canonical.csv"
    count = normalize_export(src, out, profile="appfolio")
    assert count == 6

    ledger = load_ledger(out, DEFAULT_POLICY)
    result = run_audit(ledger, DEFAULT_POLICY)
    rule_ids = {f.rule_id for f in result.findings}
    assert rule_ids == {"RESERVE_DRIFT", "ROUND_NUMBER_REPEAT"}


def test_quickbooks_payment_special_assessment_is_receipt(tmp_path: Path) -> None:
    src = tmp_path / "qb_receipt.csv"
    src.write_text(
        "Date,Transaction Type,Num,Name,Memo/Description,Account,Amount,Class\n"
        "06/01/2025,Payment,,Unit 12 Owner,Special Assessment,4020 Special Assessment,3000.00,Operating\n",
        encoding="utf-8",
    )
    out = tmp_path / "qb_out.csv"
    normalize_export(src, out, profile="quickbooks")
    ledger = load_ledger(out, DEFAULT_POLICY)
    assert ledger.transactions[0].amount_cents == -300000
    assert run_audit(ledger, DEFAULT_POLICY).findings == ()


def test_quickbooks_ach_payment_is_outgoing_expense(tmp_path: Path) -> None:
    src = tmp_path / "qb_ach.csv"
    src.write_text(
        "Date,Transaction Type,Num,Name,Memo/Description,Account,Amount,Class\n"
        "06/10/2025,ACH Payment,INV-77,Apex Roofing,Unapproved roof patch,6300 General Maintenance,-3000.00,Operating\n",
        encoding="utf-8",
    )
    out = tmp_path / "qb_ach_out.csv"
    normalize_export(src, out, profile="quickbooks")
    ledger = load_ledger(out, DEFAULT_POLICY)
    assert ledger.transactions[0].amount_cents == 300000
    assert [f.rule_id for f in run_audit(ledger, DEFAULT_POLICY).findings] == ["MISSING_APPROVAL"]


def test_direct_audit_auto_profile_preserves_source_lines_and_writes_receipt(tmp_path: Path) -> None:
    src = REPO_ROOT / "examples" / "adapters" / "quickbooks_sample.csv"
    out_dir = tmp_path / "qb_direct"

    # Dry-run writes zero files
    assert main(["audit", str(src), "--profile", "auto", "--dry-run", "--out", str(out_dir)]) == 0
    assert not out_dir.exists()

    # Full direct audit writes findings, markdown, html, and import_report.json
    assert main(["audit", str(src), "--profile", "auto", "--out", str(out_dir)]) == 0
    receipt = json.loads((out_dir / "import_report.json").read_text(encoding="utf-8"))
    assert receipt["profile"] == "quickbooks"
    assert receipt["source_records"] == 7
    assert receipt["accepted_records"] == 7
    assert receipt["excluded_records"] == 0

    findings = json.loads((out_dir / "audit_findings.json").read_text(encoding="utf-8"))
    # Line 6 in quickbooks_sample.csv is Apex Roofing $3,200 (MISSING_APPROVAL)
    missing = next(f for f in findings["findings"] if f["rule_id"] == "MISSING_APPROVAL")
    assert missing["evidence"][0]["row"] == 6


def test_fail_closed_on_undated_transaction_and_unresolved_account(tmp_path: Path) -> None:
    undated = tmp_path / "undated.csv"
    undated.write_text(
        "Date,Transaction Type,Num,Name,Memo/Description,Account,Amount,Class\n"
        ",Check,999,Mystery Vendor,Undated payout,6300 General Maintenance,-8000.00,Operating\n",
        encoding="utf-8",
    )
    with pytest.raises(AdapterError, match="missing Date on a non-subtotal transaction row"):
        ingest_ledger(undated, DEFAULT_POLICY, profile="quickbooks")

    unresolved = tmp_path / "unresolved.csv"
    unresolved.write_text(
        "Date,Transaction Type,Num,Name,Memo/Description,Account,Amount,Class\n"
        "05/01/2025,Check,101,Mystery Co,Misc item,9999 Unmapped Bucket,-500.00,Operating\n",
        encoding="utf-8",
    )
    with pytest.raises(AdapterError, match="unresolved category"):
        ingest_ledger(unresolved, DEFAULT_POLICY, profile="quickbooks")

    # Undated vendor named "Total Landscaping" with invoice/account must NOT be treated as subtotal
    total_vendor = tmp_path / "total_vendor.csv"
    total_vendor.write_text(
        "Date,Transaction Type,Num,Name,Memo/Description,Account,Amount,Class\n"
        ",Check,INV-900,Total Landscaping,Spring mow,6100 Landscaping,-900.00,Operating\n",
        encoding="utf-8",
    )
    with pytest.raises(AdapterError, match="missing Date on a non-subtotal transaction row"):
        ingest_ledger(total_vendor, DEFAULT_POLICY, profile="quickbooks")

    # Non-empty unrecognized account ZZ999 must NOT fall back to memo keyword "water"
    zz_acct = tmp_path / "zz_acct.csv"
    zz_acct.write_text(
        "Date,Transaction Type,Num,Name,Memo/Description,Account,Amount,Class\n"
        "05/01/2025,Check,102,Pipe Co,water valve fix,ZZ999,-500.00,Operating\n",
        encoding="utf-8",
    )
    with pytest.raises(AdapterError, match="unresolved category"):
        ingest_ledger(zz_acct, DEFAULT_POLICY, profile="quickbooks")

    # Non-empty unrecognized fund ("Unreserved" or "Unknown" with Reserve Study account) must fail closed
    bad_fund_1 = tmp_path / "bad_fund_1.csv"
    bad_fund_1.write_text(
        "Date,Transaction Type,Num,Name,Memo/Description,Account,Amount,Class\n"
        "05/01/2025,Check,103,Vendor A,Work,6100 Landscaping,-500.00,Unreserved\n",
        encoding="utf-8",
    )
    with pytest.raises(AdapterError, match="unresolved fund"):
        ingest_ledger(bad_fund_1, DEFAULT_POLICY, profile="quickbooks")

    bad_fund_2 = tmp_path / "bad_fund_2.csv"
    bad_fund_2.write_text(
        "Date,Transaction Type,Num,Name,Memo/Description,Account,Amount,Class\n"
        "05/01/2025,Check,104,Advisors,Study,7300 Reserve Study,-500.00,Unknown\n",
        encoding="utf-8",
    )
    with pytest.raises(AdapterError, match="unresolved fund"):
        ingest_ledger(bad_fund_2, DEFAULT_POLICY, profile="quickbooks")


def test_subtotal_row_explicitly_excluded_and_toml_mapping_override_works(tmp_path: Path) -> None:
    custom_csv = tmp_path / "custom.csv"
    custom_csv.write_text(
        "Date,Transaction Type,Document Number,Supplier Name,Memo/Description,Account,Net Amount,Department\n"
        "05/01/2025,Check,DOC-1,Green Co,Spring work,6100 Grounds Services,-3100.00,Replacement Savings\n"
        ",,,Total,,, -3100.00,\n",
        encoding="utf-8",
    )
    mapping_toml = REPO_ROOT / "examples" / "adapters" / "custom_mapping.toml"
    loaded, receipt = ingest_ledger(
        custom_csv, DEFAULT_POLICY, profile="auto", mapping_path=mapping_toml
    )
    assert len(loaded.transactions) == 1
    assert receipt.excluded_records == 1
    assert receipt.excluded_rows[0] == {"row": 3, "reason": "subtotal_row"}
    tx = loaded.transactions[0]
    assert tx.vendor == "Green Co"
    assert tx.category == "landscaping"
    assert tx.fund == "reserve"
    assert tx.amount_cents == 310000


def test_appfolio_account_priority_over_memo_keywords(tmp_path: Path) -> None:
    src = tmp_path / "af_cap.csv"
    src.write_text(
        "Date,Account,Property,Reference,Payee / Payer,Description / Memo,Debit,Credit,Class / Fund,Transaction Type\n"
        "2025-07-01,7100 Capital Repair,Oakridge HOA,INV-9,Pipe Pros,Water main replacement BD-2025-11,4500.00,,Reserve Fund,Check\n",
        encoding="utf-8",
    )
    out = tmp_path / "af_out.csv"
    normalize_export(src, out, profile="appfolio")
    ledger = load_ledger(out, DEFAULT_POLICY)
    assert ledger.transactions[0].category == "capital_repair"
    assert ledger.transactions[0].fund == "reserve"
    assert run_audit(ledger, DEFAULT_POLICY).findings == ()
