"""Offline anonymized HOA fraud-typology backtest suite and evaluation harness.

Runs the real Civic Ledger CLI pipeline with socket networking disabled across
six synthetic HOA abuse typologies and one clean baseline control ledger to
verify deterministic precision, recall, priority escalation, and privacy guards.
"""

from __future__ import annotations

from datetime import date
import json
from pathlib import Path
import socket
import pytest

from civic_ledger.cli import main
from civic_ledger.explain import load_validated_findings

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKTEST_DIR = REPO_ROOT / "examples" / "backtest"
DEFAULT_POLICY = REPO_ROOT / "rules" / "default.toml"

ALL_SCENARIOS: tuple[str, ...] = (
    "01_threshold_splitting",
    "02_expired_license_unpermitted",
    "03_excluded_vendor",
    "04_self_approval_bank_change",
    "05_round_retainer_duplicate_billing",
    "06_ambiguous_stale_negative_control",
    "07_clean_baseline_control",
)


@pytest.fixture(autouse=True)
def _block_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Guarantee zero network calls across every backtest scenario."""

    def _no_network(*args, **kwargs):
        raise RuntimeError("Network access is forbidden during offline backtest")

    monkeypatch.setattr(socket, "socket", _no_network)


def _run_scenario(scenario_name: str, out_dir: Path) -> tuple[dict, str, str]:
    scenario_dir = BACKTEST_DIR / scenario_name
    ledger_path = scenario_dir / "ledger.csv"
    vendors_path = scenario_dir / "vendors.csv"
    snapshots_dir = scenario_dir / "snapshots"

    argv = [
        "audit",
        str(ledger_path),
        "--config",
        str(DEFAULT_POLICY),
        "--format",
        "all",
        "--out",
        str(out_dir),
    ]
    if vendors_path.is_file() and snapshots_dir.is_dir():
        argv.extend(["--vendors", str(vendors_path), "--snapshots", str(snapshots_dir)])

    exit_code = main(argv)
    assert exit_code == 0, f"CLI failed for scenario {scenario_name}"

    json_text = (out_dir / "audit_findings.json").read_text(encoding="utf-8")
    md_text = (out_dir / "audit_report.md").read_text(encoding="utf-8")
    html_text = (out_dir / "audit_report.html").read_text(encoding="utf-8")
    payload = json.loads(json_text)
    return payload, md_text, html_text


def _flagged_tx_ids(finding: dict) -> list[str]:
    return sorted(ev["transaction_id"] for ev in finding["evidence"] if ev["role"] == "flagged")


def test_scenario_01_threshold_splitting(tmp_path: Path) -> None:
    payload, _, _ = _run_scenario("01_threshold_splitting", tmp_path / "s01")
    findings = payload["findings"]

    assert len(findings) == 1
    finding = findings[0]
    assert finding["rule_id"] == "SPLIT_THRESHOLD"
    assert finding["priority"] == "P2"
    assert finding["evidence_status"] == "NOT_CHECKED"
    assert _flagged_tx_ids(finding) == ["BT01-004", "BT01-005", "BT01-006"]
    assert finding["calculation"]["total_cents"] == 345000
    assert finding["calculation"]["grouping_basis"] == "project_id"


def test_scenario_02_expired_license_unpermitted(tmp_path: Path) -> None:
    payload, _, _ = _run_scenario("02_expired_license_unpermitted", tmp_path / "s02")
    findings = payload["findings"]

    by_rule = {f["rule_id"]: f for f in findings}
    assert set(by_rule) == {
        "MISSING_APPROVAL",
        "LICENSE_STATUS_CONFLICT",
        "PERMIT_NOT_CORROBORATED",
    }

    # Internal P2 finding escalates to P1 on offline corroboration CONTRADICTION.
    assert by_rule["MISSING_APPROVAL"]["priority"] == "P1"
    assert by_rule["MISSING_APPROVAL"]["evidence_status"] == "CONTRADICTION"
    assert _flagged_tx_ids(by_rule["MISSING_APPROVAL"]) == ["BT02-003"]

    assert by_rule["LICENSE_STATUS_CONFLICT"]["priority"] == "P1"
    assert by_rule["LICENSE_STATUS_CONFLICT"]["evidence_status"] == "CONTRADICTION"
    assert by_rule["LICENSE_STATUS_CONFLICT"]["calculation"]["observed_status"] == "expired"
    assert _flagged_tx_ids(by_rule["LICENSE_STATUS_CONFLICT"]) == ["BT02-003"]

    assert by_rule["PERMIT_NOT_CORROBORATED"]["priority"] == "P2"
    assert by_rule["PERMIT_NOT_CORROBORATED"]["evidence_status"] == "CONTRADICTION"
    assert by_rule["PERMIT_NOT_CORROBORATED"]["calculation"]["observed_status"] == "not_found"
    assert _flagged_tx_ids(by_rule["PERMIT_NOT_CORROBORATED"]) == ["BT02-003"]

    # Clean licensed & permitted contractor in the same ledger must not be flagged.
    all_flagged = {tx_id for f in findings for tx_id in _flagged_tx_ids(f)}
    assert "BT02-002" not in all_flagged


def test_scenario_03_excluded_vendor(tmp_path: Path) -> None:
    payload, _, _ = _run_scenario("03_excluded_vendor", tmp_path / "s03")
    findings = payload["findings"]

    by_rule = {f["rule_id"]: f for f in findings}
    assert set(by_rule) == {"MISSING_APPROVAL", "EXCLUSION_MATCH_REVIEW"}

    # Active public exclusion escalates internal finding to P0 CONTRADICTION.
    assert by_rule["MISSING_APPROVAL"]["priority"] == "P0"
    assert by_rule["MISSING_APPROVAL"]["evidence_status"] == "CONTRADICTION"
    assert _flagged_tx_ids(by_rule["MISSING_APPROVAL"]) == ["BT03-003"]

    assert by_rule["EXCLUSION_MATCH_REVIEW"]["priority"] == "P0"
    assert by_rule["EXCLUSION_MATCH_REVIEW"]["evidence_status"] == "CONTRADICTION"
    assert by_rule["EXCLUSION_MATCH_REVIEW"]["calculation"]["observed_status"] == "active"
    assert _flagged_tx_ids(by_rule["EXCLUSION_MATCH_REVIEW"]) == ["BT03-003"]

    # Clean vendor in the same ledger must not be flagged.
    all_flagged = {tx_id for f in findings for tx_id in _flagged_tx_ids(f)}
    assert "BT03-002" not in all_flagged


def test_scenario_04_self_approval_and_pre_payout_bank_change(tmp_path: Path) -> None:
    payload, md_text, html_text = _run_scenario("04_self_approval_bank_change", tmp_path / "s04")
    findings = payload["findings"]

    by_rule = {f["rule_id"]: f for f in findings}
    assert set(by_rule) == {"SELF_APPROVAL", "PRE_PAYOUT_BANK_CHANGE"}

    assert by_rule["SELF_APPROVAL"]["priority"] == "P1"
    assert by_rule["SELF_APPROVAL"]["evidence_status"] == "NOT_CHECKED"
    assert _flagged_tx_ids(by_rule["SELF_APPROVAL"]) == ["BT04-003"]

    assert by_rule["PRE_PAYOUT_BANK_CHANGE"]["priority"] == "P1"
    assert by_rule["PRE_PAYOUT_BANK_CHANGE"]["evidence_status"] == "NOT_CHECKED"
    assert by_rule["PRE_PAYOUT_BANK_CHANGE"]["calculation"]["days_since_bank_change"] == 3
    assert _flagged_tx_ids(by_rule["PRE_PAYOUT_BANK_CHANGE"]) == ["BT04-004"]

    # Strict redaction: entered_by / approved_by identifiers must never leak into outputs.
    raw_json = json.dumps(payload)
    for token in ("acct_ops_01", "acct_treasurer_02"):
        assert token not in raw_json
        assert token not in md_text
        assert token not in html_text

    # Dual-approved control row with old bank change (>14 days) must not be flagged.
    all_flagged = {tx_id for f in findings for tx_id in _flagged_tx_ids(f)}
    assert "BT04-002" not in all_flagged


def test_scenario_05_round_retainer_and_duplicate_billing(tmp_path: Path) -> None:
    payload, _, _ = _run_scenario("05_round_retainer_duplicate_billing", tmp_path / "s05")
    findings = payload["findings"]

    by_rule = {f["rule_id"]: f for f in findings}
    assert set(by_rule) == {"DUP_INVOICE", "ROUND_NUMBER_REPEAT"}

    assert by_rule["DUP_INVOICE"]["priority"] == "P1"
    assert by_rule["DUP_INVOICE"]["evidence_status"] == "NOT_CHECKED"
    assert _flagged_tx_ids(by_rule["DUP_INVOICE"]) == ["BT05-003", "BT05-006"]
    assert by_rule["DUP_INVOICE"]["calculation"]["amount_cents"] == 134050

    round_finding = by_rule["ROUND_NUMBER_REPEAT"]
    assert round_finding["priority"] == "P3"
    assert round_finding["evidence_status"] == "NOT_CHECKED"
    assert _flagged_tx_ids(round_finding) == ["BT05-002", "BT05-004", "BT05-005", "BT05-007"]
    assert round_finding["calculation"]["count"] == 4
    assert round_finding["calculation"]["total_cents"] == 280000
    # Confirm all four retainer disbursements occur on weekends (Sat=5, Sun=6).
    for ev in round_finding["evidence"]:
        assert date.fromisoformat(ev["date"]).weekday() >= 5


def test_scenario_06_ambiguous_and_stale_snapshot_negative_control(tmp_path: Path) -> None:
    payload, _, _ = _run_scenario("06_ambiguous_stale_negative_control", tmp_path / "s06")
    findings = payload["findings"]

    assert len(findings) == 2
    by_tx = {_flagged_tx_ids(f)[0]: f for f in findings}
    assert set(by_tx) == {"BT06-002", "BT06-003"}

    # Neither name-only nor stale-snapshot records may escalate to P0/P1 or CONTRADICTION.
    for finding in findings:
        assert finding["rule_id"] == "MISSING_APPROVAL"
        assert finding["priority"] == "P2"
        assert finding["evidence_status"] == "INCONCLUSIVE"

    assert any("Name-only match" in note for note in by_tx["BT06-002"]["corroboration_notes"])
    assert any(
        "predates transaction date" in note for note in by_tx["BT06-003"]["corroboration_notes"]
    )
    assert all(f["priority"] not in ("P0", "P1") for f in findings)
    assert all(f["evidence_status"] != "CONTRADICTION" for f in findings)


def test_scenario_07_clean_baseline_control_zero_false_positives(tmp_path: Path) -> None:
    payload, md_text, _ = _run_scenario("07_clean_baseline_control", tmp_path / "s07")

    assert payload["findings"] == []
    assert payload["skipped_checks"] == []
    assert payload["rows_checked"] == 14
    # Verify all 11 deterministic + corroboration rules were actually evaluated.
    assert len(payload["rules_evaluated"]) == 11
    assert "| Findings Flagged | 0 (" in md_text


@pytest.mark.parametrize("scenario_name", ALL_SCENARIOS)
def test_backtest_determinism_and_explain_schema_gate(
    scenario_name: str, tmp_path: Path
) -> None:
    out_a = tmp_path / f"{scenario_name}_a"
    out_b = tmp_path / f"{scenario_name}_b"

    _run_scenario(scenario_name, out_a)
    _run_scenario(scenario_name, out_b)

    json_a = (out_a / "audit_findings.json").read_text(encoding="utf-8")
    json_b = (out_b / "audit_findings.json").read_text(encoding="utf-8")
    assert json_a == json_b

    # Every scenario's JSON output must pass the strict findings-only privacy gate.
    validated = load_validated_findings(out_a / "audit_findings.json")
    assert validated["schema_version"] == "0.3"
