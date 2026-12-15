"""End-to-end verification against the Oakridge HOA synthetic fixture and ground truth."""

import csv
import json
from pathlib import Path

from civic_ledger.cli import main
from civic_ledger.config import load_policy
from civic_ledger.ledger import load_ledger
from civic_ledger.report import build_findings_payload, render_json, render_markdown
from civic_ledger.rules import run_audit

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURE_DIR = REPO_ROOT / "examples" / "oakridge-hoa"
LEDGER_PATH = FIXTURE_DIR / "ledger.csv"
EXPECTED_PATH = FIXTURE_DIR / "expected_findings.json"
SAMPLE_REPORT_PATH = FIXTURE_DIR / "sample_audit_report.md"
POLICY_PATH = REPO_ROOT / "rules" / "default.toml"


def test_oakridge_fixture_matches_ground_truth_exactly() -> None:
    policy = load_policy(POLICY_PATH)
    ledger = load_ledger(LEDGER_PATH, policy)
    result = run_audit(ledger, policy)

    expected = json.loads(EXPECTED_PATH.read_text(encoding="utf-8"))
    assert len(ledger.transactions) == expected["rows_total"] == 288

    expected_groups = sorted(
        (g["rule_id"], tuple(sorted(g["flagged_transaction_ids"])))
        for g in expected["expected_groups"]
    )
    actual_groups = sorted(
        (
            f.rule_id,
            tuple(sorted(ev.transaction_id for ev in f.evidence if ev.role == "flagged")),
        )
        for f in result.findings
    )

    assert actual_groups == expected_groups
    assert len(result.findings) == 8
    assert result.skipped_checks == ()


def test_every_evidence_citation_matches_source_csv_line() -> None:
    policy = load_policy(POLICY_PATH)
    ledger = load_ledger(LEDGER_PATH, policy)
    result = run_audit(ledger, policy)

    with LEDGER_PATH.open("r", encoding="utf-8", newline="") as f:
        rows_by_line = {idx: row for idx, row in enumerate(csv.DictReader(f), start=2)}

    for finding in result.findings:
        for ev in finding.evidence:
            src = rows_by_line[ev.row]
            assert ev.transaction_id == src["transaction_id"]
            assert ev.date == src["date"]
            assert ev.vendor == src["vendor"]
            assert ev.invoice_id == src["invoice_id"]
            assert f"{ev.amount_cents / 100:.2f}" == src["amount"]
            assert ev.category == src["category"]
            assert ev.fund == src["fund"]
            assert ev.description == src["description"]


def test_byte_identical_determinism_and_committed_sample_report() -> None:
    policy = load_policy(POLICY_PATH)
    ledger = load_ledger(LEDGER_PATH, policy)

    payload_a = build_findings_payload(ledger, policy, run_audit(ledger, policy))
    payload_b = build_findings_payload(ledger, policy, run_audit(ledger, policy))

    assert render_json(payload_a) == render_json(payload_b)
    md_a = render_markdown(payload_a)
    md_b = render_markdown(payload_b)
    assert md_a == md_b
    assert md_a == SAMPLE_REPORT_PATH.read_text(encoding="utf-8")


def test_cli_exit_codes(tmp_path: Path) -> None:
    out_dir = tmp_path / "out"
    assert main(["audit", str(LEDGER_PATH), "--out", str(out_dir)]) == 0
    assert (out_dir / "audit_findings.json").is_file()
    assert (out_dir / "audit_report.md").is_file()
    assert (out_dir / "audit_report.html").is_file()

    assert (
        main(["audit", str(LEDGER_PATH), "--out", str(out_dir), "--fail-on-findings"]) == 1
    )
    assert main(["validate", str(tmp_path / "missing.csv")]) == 2


def test_riverbend_nonprofit_fixture_matches_ground_truth_and_sample() -> None:
    np_dir = REPO_ROOT / "examples" / "riverbend-nonprofit"
    np_policy = load_policy(REPO_ROOT / "rules" / "nonprofit.toml")
    np_ledger = load_ledger(np_dir / "ledger.csv", np_policy)
    result = run_audit(np_ledger, np_policy)

    expected = json.loads((np_dir / "expected_findings.json").read_text(encoding="utf-8"))
    assert len(np_ledger.transactions) == expected["rows_total"] == 60

    expected_groups = sorted(
        (g["rule_id"], tuple(sorted(g["flagged_transaction_ids"])))
        for g in expected["expected_groups"]
    )
    actual_groups = sorted(
        (
            f.rule_id,
            tuple(sorted(ev.transaction_id for ev in f.evidence if ev.role == "flagged")),
        )
        for f in result.findings
    )
    assert actual_groups == expected_groups
    assert len(result.findings) == 5

    payload = build_findings_payload(np_ledger, np_policy, result)
    assert render_markdown(payload) == (np_dir / "sample_audit_report.md").read_text(encoding="utf-8")
