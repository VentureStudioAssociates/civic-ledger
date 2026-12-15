"""Tests for QuickBooks Online and AppFolio HOA CSV normalization adapters."""

from pathlib import Path

from civic_ledger.adapters import normalize_export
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
