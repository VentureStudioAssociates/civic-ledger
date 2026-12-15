"""Tests for strict CSV ledger parsing, validation, and normalization."""

from pathlib import Path
import pytest

from civic_ledger.config import load_policy
from civic_ledger.ledger import LedgerValidationError, load_ledger

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_POLICY = load_policy(REPO_ROOT / "rules" / "default.toml")

HEADER = "date,transaction_id,vendor,invoice_id,amount,category,fund,payment_method,approval_id,project_id,description\n"


def _write_csv(tmp_path: Path, body: str, header: str = HEADER) -> Path:
    p = tmp_path / "ledger.csv"
    p.write_text(header + body, encoding="utf-8")
    return p


def test_valid_ledger_with_and_without_description(tmp_path: Path) -> None:
    p_with = _write_csv(
        tmp_path,
        "2025-01-10,TX0001,Greenleaf  Grounds,INV-1,1250.50,landscaping,operating,ach,,,Routine service\n",
    )
    loaded = load_ledger(p_with, DEFAULT_POLICY)
    assert len(loaded.transactions) == 1
    tx = loaded.transactions[0]
    assert tx.row_number == 2
    assert tx.amount_cents == 125050
    assert tx.vendor == "Greenleaf  Grounds"
    assert tx.vendor_norm == "greenleaf grounds"
    assert tx.description == "Routine service"

    header_no_desc = "date,transaction_id,vendor,invoice_id,amount,category,fund,payment_method,approval_id,project_id\n"
    p_without = _write_csv(
        tmp_path,
        "2025-01-10,TX0001,Greenleaf Grounds,INV-1,1250.50,landscaping,operating,ach,,\n",
        header=header_no_desc,
    )
    loaded2 = load_ledger(p_without, DEFAULT_POLICY)
    assert loaded2.transactions[0].description == ""


@pytest.mark.parametrize(
    "bad_row,match",
    [
        ("01/10/2025,TX1,V,I,10.00,landscaping,operating,ach,,,d\n", "invalid date"),
        ("2025-02-30,TX1,V,I,10.00,landscaping,operating,ach,,,d\n", "invalid calendar date"),
        ("2025-01-10,,V,I,10.00,landscaping,operating,ach,,,d\n", "transaction_id is required"),
        ("2025-01-10,TX1,,I,10.00,landscaping,operating,ach,,,d\n", "vendor is required"),
        ("2025-01-10,TX1,V,I,10.5,landscaping,operating,ach,,,d\n", "invalid amount"),
        ("2025-01-10,TX1,V,I,$10.00,landscaping,operating,ach,,,d\n", "invalid amount"),
        ("2025-01-10,TX1,V,I,10.00,made_up_cat,operating,ach,,,d\n", "unknown category"),
        ("2025-01-10,TX1,V,I,10.00,landscaping,slush,ach,,,d\n", "invalid fund"),
        ("2025-01-10,TX1,V,I,10.00,landscaping,operating,crypto,,,d\n", "invalid payment_method"),
    ],
)
def test_invalid_rows_rejected(tmp_path: Path, bad_row: str, match: str) -> None:
    p = _write_csv(tmp_path, bad_row)
    with pytest.raises(LedgerValidationError, match=match):
        load_ledger(p, DEFAULT_POLICY)


def test_duplicate_transaction_id_rejected(tmp_path: Path) -> None:
    p = _write_csv(
        tmp_path,
        "2025-01-10,TX1,Vendor A,I1,10.00,landscaping,operating,ach,,,a\n"
        "2025-01-11,TX1,Vendor B,I2,20.00,landscaping,operating,ach,,,b\n",
    )
    with pytest.raises(LedgerValidationError, match="duplicate transaction_id"):
        load_ledger(p, DEFAULT_POLICY)


def test_embedded_newline_rejected(tmp_path: Path) -> None:
    p = _write_csv(
        tmp_path,
        '2025-01-10,TX1,Vendor A,I1,10.00,landscaping,operating,ach,,,"line1\nline2"\n',
    )
    with pytest.raises(LedgerValidationError, match="embedded newlines"):
        load_ledger(p, DEFAULT_POLICY)
