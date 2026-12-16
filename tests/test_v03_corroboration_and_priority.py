"""Comprehensive tests for Civic Ledger v0.3: priority, evidence status, offline corroboration, and control events."""

from __future__ import annotations

import json
from pathlib import Path
import socket
import pytest

from civic_ledger.cli import main
from civic_ledger.config import load_policy
from civic_ledger.corroboration import (
    CorroborationError,
    apply_corroboration,
    load_snapshots,
    load_vendor_registry,
)
from civic_ledger.explain import PrivacyBoundaryError, generate_board_prompt, validate_findings_payload
from civic_ledger.ledger import LedgerValidationError, load_ledger
from civic_ledger.report import build_findings_payload, render_html, render_json, render_markdown
from civic_ledger.rules import run_audit

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_POLICY_PATH = REPO_ROOT / "rules" / "default.toml"
OAKRIDGE_DIR = REPO_ROOT / "examples" / "oakridge-hoa"
OAKRIDGE_POLICY = load_policy(DEFAULT_POLICY_PATH)


def _write_csv(path: Path, header: str, rows: list[str]) -> Path:
    path.write_text(header + "\n" + "\n".join(rows) + "\n", encoding="utf-8")
    return path


def test_oakridge_offline_corroboration_end_to_end(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Verify Oakridge HOA fixtures demonstrate P2->P1 escalation, CORROBORATED, and INCONCLUSIVE offline."""

    def _no_network(*args, **kwargs):
        raise RuntimeError("Network access is forbidden during offline corroboration")

    monkeypatch.setattr(socket, "socket", _no_network)

    out_dir = tmp_path / "oakridge-corrob"
    rc = main(
        [
            "audit",
            str(OAKRIDGE_DIR / "ledger.csv"),
            "--vendors",
            str(OAKRIDGE_DIR / "vendors.csv"),
            "--snapshots",
            str(OAKRIDGE_DIR / "snapshots"),
            "--out",
            str(out_dir),
        ]
    )
    assert rc == 0

    payload = json.loads((out_dir / "audit_findings.json").read_text(encoding="utf-8"))
    md = (out_dir / "audit_report.md").read_text(encoding="utf-8")
    html_out = (out_dir / "audit_report.html").read_text(encoding="utf-8")

    # Findings JSON passes strict privacy boundary validation for `explain`.
    validate_findings_payload(payload)
    prompt = generate_board_prompt(payload)
    assert "SPLIT_THRESHOLD-TX0110-TX0114" in prompt

    by_id = {f["finding_id"]: f for f in payload["findings"]}

    # (a) P2 -> P1 escalation on CONTRADICTION (Ridgeway Electrical expired license).
    split_finding = by_id["SPLIT_THRESHOLD-TX0110-TX0114"]
    assert split_finding["priority"] == "P1"
    assert split_finding["evidence_status"] == "CONTRADICTION"
    assert any("CA-CSLB-774210" in note for note in split_finding["corroboration_notes"])

    lic_finding = by_id["LICENSE_STATUS_CONFLICT-TX0110-TX0114"]
    assert lic_finding["priority"] == "P1"
    assert lic_finding["evidence_status"] == "CONTRADICTION"
    assert lic_finding["calculation"]["authoritative_id"] == "CA-CSLB-774210"

    # (b) CORROBORATED (Apex Roofing & Gutters active license + issued permit).
    apex_finding = by_id["MISSING_APPROVAL-TX0092"]
    assert apex_finding["priority"] == "P2"
    assert apex_finding["evidence_status"] == "CORROBORATED"
    assert any("CA-CSLB-551890" in note for note in apex_finding["corroboration_notes"])
    assert any("PRM-OAK-2025-0412" in note for note in apex_finding["corroboration_notes"])

    # (c) INCONCLUSIVE (Brightside Handyman LLC has no license_id; name-only match rejected).
    brightside_finding = by_id["ROUND_NUMBER_REPEAT-TX0200-TX0209-TX0218"]
    assert brightside_finding["priority"] == "P3"
    assert brightside_finding["evidence_status"] == "INCONCLUSIVE"
    assert any("Name-only match" in note for note in brightside_finding["corroboration_notes"])
    assert not any(
        f["rule_id"] == "LICENSE_STATUS_CONFLICT"
        and any(ev["vendor"] == "Brightside Handyman LLC" for ev in f["evidence"])
        for f in payload["findings"]
    )

    # (d) NOT_APPLICABLE when vendor is not subject to contractor license/permit checks.
    assert by_id["FEE_SPIKE-TX0221"]["evidence_status"] == "NOT_APPLICABLE"
    assert by_id["MISSING_APPROVAL-TX0256"]["evidence_status"] == "NOT_APPLICABLE"

    # Markdown and HTML emit both dimensions and interactive priority filter pills.
    assert "[P1 | CONTRADICTION]" in md
    assert "[P2 | CORROBORATED]" in md
    assert "[P3 | INCONCLUSIVE]" in md
    assert 'data-filter-priority="ALL"' in html_out
    assert 'data-filter-priority="P1"' in html_out
    assert 'data-filter-priority="P2"' in html_out
    assert 'data-filter-priority="P3"' in html_out
    assert 'data-filter-priority="P0"' not in html_out  # No P0 findings in Oakridge HOA demo
    assert 'data-priority="P1" data-evidence-status="CONTRADICTION"' in html_out
    assert "http://" not in html_out
    assert "https://" not in html_out
    assert "localStorage" not in html_out


def test_strict_id_plus_jurisdiction_rejects_name_only_exclusion_and_permit_matches(
    tmp_path: Path,
) -> None:
    """Name-only matches in exclusions/permits/licenses must return INCONCLUSIVE, never CONTRADICTION."""
    ledger_path = _write_csv(
        tmp_path / "ledger.csv",
        "date,transaction_id,vendor,invoice_id,amount,category,fund,payment_method,approval_id,project_id",
        [
            "2025-06-10,TX1,Summit Builders LLC,INV-1,3200.00,general_maintenance,operating,check,,",
        ],
    )
    # Vendor has blank entity_id and blank permit_id — only vendor name matches snapshot!
    vendors_path = _write_csv(
        tmp_path / "vendors.csv",
        "vendor,jurisdiction,entity_id,license_id,permit_id,requires_license,requires_permit",
        [
            "Summit Builders LLC,US-CA,,,,false,true",
        ],
    )
    snap_dir = tmp_path / "snapshots"
    snap_dir.mkdir()
    (snap_dir / "exclusions.json").write_text(
        json.dumps(
            {
                "snapshot_type": "public_exclusions",
                "as_of_date": "2025-12-31",
                "source": "Synthetic Exclusions",
                "records": [
                    {
                        "entity_id": "UEI-999999",
                        "jurisdiction": "US-CA",
                        "business_name": "Summit Builders LLC",
                        "status": "active",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (snap_dir / "permits.json").write_text(
        json.dumps(
            {
                "snapshot_type": "municipal_permits",
                "as_of_date": "2025-12-31",
                "source": "Synthetic Permits",
                "records": [
                    {
                        "permit_id": "PRM-999",
                        "jurisdiction": "US-CA",
                        "business_name": "Summit Builders LLC",
                        "status": "revoked",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    ledger = load_ledger(ledger_path, OAKRIDGE_POLICY)
    result = apply_corroboration(
        ledger,
        OAKRIDGE_POLICY,
        run_audit(ledger, OAKRIDGE_POLICY),
        load_vendor_registry(vendors_path),
        load_snapshots(snap_dir),
    )

    # Only the internal MISSING_APPROVAL finding should exist; zero false EXCLUSION or PERMIT contradictions.
    assert [f.rule_id for f in result.findings] == ["MISSING_APPROVAL"]
    assert result.findings[0].priority == "P2"
    assert result.findings[0].evidence_status == "INCONCLUSIVE"
    assert any("Name-only match" in n for n in result.findings[0].corroboration_notes)


def test_exclusion_match_and_permit_not_corroborated_with_p0_html_pill(tmp_path: Path) -> None:
    """Exact entity_id + jurisdiction exclusion triggers P0; missing permit_id in covered jurisdiction triggers PERMIT_NOT_CORROBORATED."""
    ledger_path = _write_csv(
        tmp_path / "ledger.csv",
        "date,transaction_id,vendor,invoice_id,amount,category,fund,payment_method,approval_id,project_id",
        [
            "2025-06-10,TX1,Debarred Contractor LLC,INV-1,3200.00,general_maintenance,operating,check,,",
            "2025-06-12,TX2,Unpermitted Roofers Inc,INV-2,1500.00,capital_repair,reserve,check,BD-2025-10,",
        ],
    )
    vendors_path = _write_csv(
        tmp_path / "vendors.csv",
        "vendor,jurisdiction,entity_id,license_id,permit_id,requires_license,requires_permit",
        [
            "Debarred Contractor LLC,US-FED,UEI-BAD-001,,,false,false",
            "Unpermitted Roofers Inc,US-CA,,,PRM-MISSING-404,false,true",
        ],
    )
    snap_dir = tmp_path / "snapshots"
    snap_dir.mkdir()
    (snap_dir / "exclusions.json").write_text(
        json.dumps(
            {
                "snapshot_type": "public_exclusions",
                "as_of_date": "2025-12-31",
                "source": "Synthetic Federal Exclusions",
                "records": [
                    {
                        "entity_id": "UEI-BAD-001",
                        "jurisdiction": "US-FED",
                        "business_name": "Debarred Contractor LLC",
                        "status": "active",
                        "effective_date": "2024-01-01",
                        "expiration_date": "2027-01-01",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (snap_dir / "permits.json").write_text(
        json.dumps(
            {
                "snapshot_type": "municipal_permits",
                "as_of_date": "2025-12-31",
                "source": "Synthetic Municipal Permits",
                "records": [
                    {
                        "permit_id": "PRM-OTHER-001",
                        "jurisdiction": "US-CA",
                        "business_name": "Other Co",
                        "status": "issued",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    ledger = load_ledger(ledger_path, OAKRIDGE_POLICY)
    result = apply_corroboration(
        ledger,
        OAKRIDGE_POLICY,
        run_audit(ledger, OAKRIDGE_POLICY),
        load_vendor_registry(vendors_path),
        load_snapshots(snap_dir),
    )

    by_rule = {f.rule_id: f for f in result.findings}
    assert set(by_rule) == {"MISSING_APPROVAL", "EXCLUSION_MATCH_REVIEW", "PERMIT_NOT_CORROBORATED"}
    # MISSING_APPROVAL on Debarred Contractor LLC escalated P2 -> P0 on active exclusion match.
    assert by_rule["MISSING_APPROVAL"].priority == "P0"
    assert by_rule["MISSING_APPROVAL"].evidence_status == "CONTRADICTION"
    assert by_rule["EXCLUSION_MATCH_REVIEW"].priority == "P0"
    assert by_rule["PERMIT_NOT_CORROBORATED"].priority == "P2"
    assert by_rule["PERMIT_NOT_CORROBORATED"].calculation["observed_status"] == "not_found"

    payload = build_findings_payload(ledger, OAKRIDGE_POLICY, result)
    validate_findings_payload(payload)
    html_out = render_html(payload)
    assert 'data-filter-priority="P0"' in html_out
    assert 'data-priority="P0" data-evidence-status="CONTRADICTION"' in html_out


def test_ambiguous_snapshot_records_return_inconclusive(tmp_path: Path) -> None:
    """Conflicting duplicate snapshot records for the same (id, jurisdiction) must return INCONCLUSIVE."""
    ledger_path = _write_csv(
        tmp_path / "ledger.csv",
        "date,transaction_id,vendor,invoice_id,amount,category,fund,payment_method,approval_id,project_id",
        [
            "2025-06-10,TX1,Ambiguous Electric,INV-1,3000.00,general_maintenance,operating,check,,",
        ],
    )
    vendors_path = _write_csv(
        tmp_path / "vendors.csv",
        "vendor,jurisdiction,entity_id,license_id,permit_id,requires_license,requires_permit",
        [
            "Ambiguous Electric,US-CA,,CA-LIC-555,,true,false",
        ],
    )
    snap_dir = tmp_path / "snapshots"
    snap_dir.mkdir()
    (snap_dir / "licenses.json").write_text(
        json.dumps(
            {
                "snapshot_type": "contractor_licenses",
                "as_of_date": "2025-12-31",
                "source": "Synthetic Ambiguous Licenses",
                "records": [
                    {
                        "license_id": "CA-LIC-555",
                        "jurisdiction": "US-CA",
                        "business_name": "Ambiguous Electric",
                        "status": "active",
                    },
                    {
                        "license_id": "CA-LIC-555",
                        "jurisdiction": "US-CA",
                        "business_name": "Ambiguous Electric",
                        "status": "expired",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    ledger = load_ledger(ledger_path, OAKRIDGE_POLICY)
    result = apply_corroboration(
        ledger,
        OAKRIDGE_POLICY,
        run_audit(ledger, OAKRIDGE_POLICY),
        load_vendor_registry(vendors_path),
        load_snapshots(snap_dir),
    )
    assert [f.rule_id for f in result.findings] == ["MISSING_APPROVAL"]
    assert result.findings[0].evidence_status == "INCONCLUSIVE"
    assert result.findings[0].priority == "P2"


def test_self_approval_and_pre_payout_bank_change_controls(tmp_path: Path) -> None:
    """Optional entered_by/approved_by and bank_account_changed_date trigger deterministic P1 findings."""
    ledger_path = _write_csv(
        tmp_path / "control_events.csv",
        "date,transaction_id,vendor,invoice_id,amount,category,fund,payment_method,approval_id,project_id,entered_by,approved_by,bank_account_changed_date",
        [
            # Triggers SELF_APPROVAL (case/space normalized match)
            "2025-05-10,TX1,Vendor A,INV-1,800.00,general_maintenance,operating,ach,BD-2025-1,,treasurer_acct, TREASURER_ACCT ,",
            # Clean separation of duties (different entered_by vs approved_by)
            "2025-05-11,TX2,Vendor B,INV-2,800.00,general_maintenance,operating,ach,BD-2025-2,,bookkeeper_acct,treasurer_acct,",
            # Triggers PRE_PAYOUT_BANK_CHANGE (5 days after bank change, within default 14-day window)
            "2025-05-20,TX3,Vendor C,INV-3,1200.00,general_maintenance,operating,ach,BD-2025-3,,,,2025-05-15",
            # Triggers PRE_PAYOUT_BANK_CHANGE at exact boundary (14 days)
            "2025-05-29,TX4,Vendor D,INV-4,1200.00,general_maintenance,operating,ach,BD-2025-4,,,,2025-05-15",
            # Outside window (15 days after bank change) -> clean
            "2025-05-30,TX5,Vendor E,INV-5,1200.00,general_maintenance,operating,ach,BD-2025-5,,,,2025-05-15",
            # Bank change AFTER payout date -> clean
            "2025-05-10,TX6,Vendor F,INV-6,1200.00,general_maintenance,operating,ach,BD-2025-6,,,,2025-05-15",
            # Exempt internal_transfer -> clean even with matching entered_by/approved_by & bank change
            "2025-05-16,TX7,Internal Transfer,TR-1,1000.00,internal_transfer,operating,transfer,BD-2025-7,,treasurer_acct,treasurer_acct,2025-05-15",
            # Receipt (negative amount) -> clean
            "2025-05-16,TX8,Dues Batch,DUES-1,-500.00,hoa_dues,operating,ach,BD-2025-8,,treasurer_acct,treasurer_acct,2025-05-15",
        ],
    )
    ledger = load_ledger(ledger_path, OAKRIDGE_POLICY)
    result = run_audit(ledger, OAKRIDGE_POLICY)

    actual = [(f.rule_id, f.priority, f.evidence_status, f.evidence[0].transaction_id) for f in result.findings]
    assert actual == [
        ("SELF_APPROVAL", "P1", "NOT_CHECKED", "TX1"),
        ("PRE_PAYOUT_BANK_CHANGE", "P1", "NOT_CHECKED", "TX3"),
        ("PRE_PAYOUT_BANK_CHANGE", "P1", "NOT_CHECKED", "TX4"),
    ]

    # Validate findings JSON through strict privacy boundary gate and Markdown/HTML rendering.
    payload = build_findings_payload(ledger, OAKRIDGE_POLICY, result)
    validate_findings_payload(payload)
    md = render_markdown(payload)
    html_out = render_html(payload)
    assert "SELF_APPROVAL" in md and "PRE_PAYOUT_BANK_CHANGE" in md
    assert "Self-Approval Control Event" in html_out
    assert "Pre-Payout Bank-Account Change" in html_out


def test_invalid_bank_change_date_and_incomplete_corroboration_args_fail_closed(
    tmp_path: Path,
) -> None:
    bad_csv = _write_csv(
        tmp_path / "bad_date.csv",
        "date,transaction_id,vendor,invoice_id,amount,category,fund,payment_method,approval_id,project_id,bank_account_changed_date",
        [
            "2025-05-10,TX1,Vendor A,INV-1,500.00,general_maintenance,operating,ach,BD-1,,05/01/2025",
        ],
    )
    with pytest.raises(LedgerValidationError, match="bank_account_changed_date"):
        load_ledger(bad_csv, OAKRIDGE_POLICY)

    # CLI requires both --vendors and --snapshots together.
    assert (
        main(
            [
                "audit",
                str(OAKRIDGE_DIR / "ledger.csv"),
                "--vendors",
                str(OAKRIDGE_DIR / "vendors.csv"),
                "--out",
                str(tmp_path / "out1"),
            ]
        )
        == 2
    )
    assert (
        main(
            [
                "audit",
                str(OAKRIDGE_DIR / "ledger.csv"),
                "--snapshots",
                str(OAKRIDGE_DIR / "snapshots"),
                "--out",
                str(tmp_path / "out2"),
            ]
        )
        == 2
    )


def test_explain_rejects_invalid_v03_priority_and_evidence_status(tmp_path: Path) -> None:
    out_dir = tmp_path / "demo"
    assert main(["demo", "--out", str(out_dir)]) == 0
    base = json.loads((out_dir / "audit_findings.json").read_text(encoding="utf-8"))

    bad_prio = json.loads(json.dumps(base))
    bad_prio["findings"][0]["priority"] = "CRITICAL"
    with pytest.raises(PrivacyBoundaryError, match="invalid priority"):
        validate_findings_payload(bad_prio)

    bad_ev = json.loads(json.dumps(base))
    bad_ev["findings"][0]["evidence_status"] = "GUESS"
    with pytest.raises(PrivacyBoundaryError, match="invalid evidence_status"):
        validate_findings_payload(bad_ev)


def test_self_approval_redacts_personal_identifiers_across_all_outputs(tmp_path: Path) -> None:
    """Blocker 1: raw entered_by/approved_by emails/identifiers must never leak into JSON, MD, HTML, or explain."""
    ledger_path = _write_csv(
        tmp_path / "self_approval_pii.csv",
        "date,transaction_id,vendor,invoice_id,amount,category,fund,payment_method,approval_id,project_id,entered_by,approved_by",
        [
            "2025-05-10,TX1,Vendor A,INV-1,800.00,general_maintenance,operating,ach,BD-2025-1,,alice.treasurer@example.org,ALICE.TREASURER@EXAMPLE.ORG",
        ],
    )
    ledger = load_ledger(ledger_path, OAKRIDGE_POLICY)
    result = run_audit(ledger, OAKRIDGE_POLICY)
    assert [f.rule_id for f in result.findings] == ["SELF_APPROVAL"]

    payload = build_findings_payload(ledger, OAKRIDGE_POLICY, result)
    validate_findings_payload(payload)
    json_out = render_json(payload)
    md_out = render_markdown(payload)
    html_out = render_html(payload)
    prompt_out = generate_board_prompt(payload)

    for surface in (json_out, md_out, html_out, prompt_out):
        low = surface.casefold()
        assert "alice.treasurer@example.org" not in low
        assert "alice.treasurer" not in low


def test_mismatched_id_uncovered_jurisdiction_and_unknown_exclusion_status_return_inconclusive(
    tmp_path: Path,
) -> None:
    """Blocker 2: mismatched ID on same business name, uncovered jurisdiction, or unknown exclusion status -> INCONCLUSIVE."""
    ledger_path = _write_csv(
        tmp_path / "ledger.csv",
        "date,transaction_id,vendor,invoice_id,amount,category,fund,payment_method,approval_id,project_id",
        [
            "2025-04-19,TX1,Same Name Co,INV-1,3000.00,general_maintenance,operating,check,,",
            "2025-04-19,TX2,Out Of State Co,INV-2,3000.00,general_maintenance,operating,check,,",
            "2025-04-19,TX3,Unknown Status Co,INV-3,3000.00,general_maintenance,operating,check,,",
        ],
    )
    vendors_path = _write_csv(
        tmp_path / "vendors.csv",
        "vendor,jurisdiction,entity_id,license_id,permit_id,requires_license,requires_permit",
        [
            "Same Name Co,US-CA,CA-SOS-111111,,PRM-111,false,true",
            "Out Of State Co,US-TX,TX-SOS-222222,,,false,false",
            "Unknown Status Co,US-CA,CA-SOS-333333,,,false,false",
        ],
    )
    snap_dir = tmp_path / "snapshots"
    snap_dir.mkdir()
    (snap_dir / "exclusions.json").write_text(
        json.dumps(
            {
                "snapshot_type": "public_exclusions",
                "as_of_date": "2025-12-31",
                "source": "Synthetic Exclusions",
                "records": [
                    {
                        "entity_id": "CA-SOS-999999",
                        "jurisdiction": "US-CA",
                        "business_name": "Same Name Co",
                        "status": "active",
                        "effective_date": "2024-01-01",
                        "expiration_date": "2027-01-01",
                    },
                    {
                        "entity_id": "CA-SOS-333333",
                        "jurisdiction": "US-CA",
                        "business_name": "Unknown Status Co",
                        "status": "pending_review",
                        "effective_date": "2024-01-01",
                        "expiration_date": "2027-01-01",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    (snap_dir / "permits.json").write_text(
        json.dumps(
            {
                "snapshot_type": "municipal_permits",
                "as_of_date": "2025-12-31",
                "source": "Synthetic Permits",
                "records": [
                    {
                        "permit_id": "PRM-999",
                        "jurisdiction": "US-CA",
                        "business_name": "Same Name Co",
                        "status": "issued",
                        "issued_date": "2025-01-01",
                        "expiration_date": "2025-12-31",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    ledger = load_ledger(ledger_path, OAKRIDGE_POLICY)
    result = apply_corroboration(
        ledger,
        OAKRIDGE_POLICY,
        run_audit(ledger, OAKRIDGE_POLICY),
        load_vendor_registry(vendors_path),
        load_snapshots(snap_dir),
    )

    # No false standalone contradictions (especially no false PERMIT_NOT_CORROBORATED on Same Name Co).
    assert [f.rule_id for f in result.findings] == [
        "MISSING_APPROVAL",
        "MISSING_APPROVAL",
        "MISSING_APPROVAL",
    ]
    by_tx = {f.evidence[0].transaction_id: f for f in result.findings}
    for tx_id in ("TX1", "TX2", "TX3"):
        assert by_tx[tx_id].evidence_status == "INCONCLUSIVE"
        assert by_tx[tx_id].priority == "P2"


def test_ambiguous_overlapping_records_are_order_independent(tmp_path: Path) -> None:
    """Blocker 3: conflicting exclusion/license/permit records must yield identical INCONCLUSIVE output regardless of order."""
    ledger_path = _write_csv(
        tmp_path / "ledger.csv",
        "date,transaction_id,vendor,invoice_id,amount,category,fund,payment_method,approval_id,project_id",
        [
            "2025-04-19,TX0092,Apex Roofing & Gutters,ARG-2025-144,3200.00,general_maintenance,operating,check,,",
        ],
    )
    vendors_path = _write_csv(
        tmp_path / "vendors.csv",
        "vendor,jurisdiction,entity_id,license_id,permit_id,requires_license,requires_permit",
        [
            "Apex Roofing & Gutters,US-CA,CA-SOS-339812,CA-CSLB-551890,PRM-OAK-2025-0412,true,true",
        ],
    )
    ledger = load_ledger(ledger_path, OAKRIDGE_POLICY)
    registry = load_vendor_registry(vendors_path)

    excl_apr18 = {
        "entity_id": "CA-SOS-339812",
        "jurisdiction": "US-CA",
        "business_name": "Apex Roofing & Gutters",
        "status": "active",
        "effective_date": "2024-01-01",
        "expiration_date": "2025-04-18",
    }
    excl_apr20 = {
        "entity_id": "CA-SOS-339812",
        "jurisdiction": "US-CA",
        "business_name": "Apex Roofing & Gutters",
        "status": "active",
        "effective_date": "2024-01-01",
        "expiration_date": "2025-04-20",
    }
    lic_valid = {
        "license_id": "CA-CSLB-551890",
        "jurisdiction": "US-CA",
        "business_name": "Apex Roofing & Gutters",
        "status": "active",
        "effective_date": "2023-01-01",
        "expiration_date": "2027-01-01",
    }
    lic_expired = {
        "license_id": "CA-CSLB-551890",
        "jurisdiction": "US-CA",
        "business_name": "Apex Roofing & Gutters",
        "status": "active",
        "effective_date": "2023-01-01",
        "expiration_date": "2025-04-18",
    }
    prm_valid = {
        "permit_id": "PRM-OAK-2025-0412",
        "jurisdiction": "US-CA",
        "business_name": "Apex Roofing & Gutters",
        "status": "issued",
        "issued_date": "2025-04-10",
        "expiration_date": "2025-10-10",
    }
    prm_future = {
        "permit_id": "PRM-OAK-2025-0412",
        "jurisdiction": "US-CA",
        "business_name": "Apex Roofing & Gutters",
        "status": "issued",
        "issued_date": "2025-04-20",
        "expiration_date": "2025-10-10",
    }

    outputs: list[str] = []
    for label, excl_order, lic_order, prm_order in (
        ("order_a", [excl_apr18, excl_apr20], [lic_valid, lic_expired], [prm_valid, prm_future]),
        ("order_b", [excl_apr20, excl_apr18], [lic_expired, lic_valid], [prm_future, prm_valid]),
    ):
        sdir = tmp_path / label
        sdir.mkdir()
        (sdir / "exclusions.json").write_text(
            json.dumps(
                {
                    "snapshot_type": "public_exclusions",
                    "as_of_date": "2025-12-31",
                    "source": "Synthetic Exclusions",
                    "records": excl_order,
                }
            ),
            encoding="utf-8",
        )
        (sdir / "licenses.json").write_text(
            json.dumps(
                {
                    "snapshot_type": "contractor_licenses",
                    "as_of_date": "2025-12-31",
                    "source": "Synthetic Licenses",
                    "records": lic_order,
                }
            ),
            encoding="utf-8",
        )
        (sdir / "permits.json").write_text(
            json.dumps(
                {
                    "snapshot_type": "municipal_permits",
                    "as_of_date": "2025-12-31",
                    "source": "Synthetic Permits",
                    "records": prm_order,
                }
            ),
            encoding="utf-8",
        )
        res = apply_corroboration(
            ledger, OAKRIDGE_POLICY, run_audit(ledger, OAKRIDGE_POLICY), registry, load_snapshots(sdir)
        )
        assert [f.rule_id for f in res.findings] == ["MISSING_APPROVAL"]
        assert res.findings[0].priority == "P2"
        assert res.findings[0].evidence_status == "INCONCLUSIVE"
        outputs.append(render_json(build_findings_payload(ledger, OAKRIDGE_POLICY, res)))

    assert outputs[0] == outputs[1]


def test_historical_validity_boundaries_against_transaction_date(tmp_path: Path) -> None:
    """Blocker 4: evaluate permit/license/exclusion validity strictly against transaction date, not snapshot date."""
    ledger_path = _write_csv(
        tmp_path / "ledger.csv",
        "date,transaction_id,vendor,invoice_id,amount,category,fund,payment_method,approval_id,project_id",
        [
            # Permit issued AFTER tx date (2025-04-20 > 2025-04-19) -> CONTRADICTION
            "2025-04-19,TX_PRM_AFTER,Late Permit Co,INV-1,3200.00,general_maintenance,operating,check,,",
            # Permit valid ON tx date (2025-04-19 == issued_date == expiration_date) -> CORROBORATED
            "2025-04-19,TX_PRM_ON,On Time Permit Co,INV-2,3200.00,general_maintenance,operating,check,,",
            # License status='expired' as of snapshot, but expires AFTER tx date (2025-06-01 >= 2025-04-19) -> CORROBORATED
            "2025-04-19,TX_LIC_VALID_HIST,Hist Valid Lic Co,INV-3,3200.00,general_maintenance,operating,check,,",
            # Same license ON expiration boundary (2025-06-01 == 2025-06-01) -> CORROBORATED
            "2025-06-01,TX_LIC_ON_EXP,Hist Valid Lic Co,INV-4,3200.00,general_maintenance,operating,check,,",
            # Same license AFTER expiration (2025-06-02 > 2025-06-01) -> CONTRADICTION
            "2025-06-02,TX_LIC_AFTER_EXP,Hist Valid Lic Co,INV-5,3200.00,general_maintenance,operating,check,,",
            # Missing dates on active license -> INCONCLUSIVE
            "2025-04-19,TX_MISSING_DATES,Undated Co,INV-6,3200.00,general_maintenance,operating,check,,",
        ],
    )
    vendors_path = _write_csv(
        tmp_path / "vendors.csv",
        "vendor,jurisdiction,entity_id,license_id,permit_id,requires_license,requires_permit",
        [
            "Late Permit Co,US-CA,,,PRM-LATE,false,true",
            "On Time Permit Co,US-CA,,,PRM-ON,false,true",
            "Hist Valid Lic Co,US-CA,,LIC-HIST,,true,false",
            "Undated Co,US-CA,,LIC-UNDATED,,true,false",
        ],
    )
    snap_dir = tmp_path / "snapshots"
    snap_dir.mkdir()
    (snap_dir / "permits.json").write_text(
        json.dumps(
            {
                "snapshot_type": "municipal_permits",
                "as_of_date": "2025-12-31",
                "source": "Synthetic Permits",
                "records": [
                    {
                        "permit_id": "PRM-LATE",
                        "jurisdiction": "US-CA",
                        "business_name": "Late Permit Co",
                        "status": "issued",
                        "issued_date": "2025-04-20",
                        "expiration_date": "2025-10-10",
                    },
                    {
                        "permit_id": "PRM-ON",
                        "jurisdiction": "US-CA",
                        "business_name": "On Time Permit Co",
                        "status": "issued",
                        "issued_date": "2025-04-19",
                        "expiration_date": "2025-04-19",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    (snap_dir / "licenses.json").write_text(
        json.dumps(
            {
                "snapshot_type": "contractor_licenses",
                "as_of_date": "2025-12-31",
                "source": "Synthetic Licenses",
                "records": [
                    {
                        "license_id": "LIC-HIST",
                        "jurisdiction": "US-CA",
                        "business_name": "Hist Valid Lic Co",
                        "status": "expired",
                        "effective_date": "2023-01-01",
                        "expiration_date": "2025-06-01",
                    },
                    {
                        "license_id": "LIC-UNDATED",
                        "jurisdiction": "US-CA",
                        "business_name": "Undated Co",
                        "status": "active",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    ledger = load_ledger(ledger_path, OAKRIDGE_POLICY)
    result = apply_corroboration(
        ledger,
        OAKRIDGE_POLICY,
        run_audit(ledger, OAKRIDGE_POLICY),
        load_vendor_registry(vendors_path),
        load_snapshots(snap_dir),
    )

    missing_by_tx = {
        f.evidence[0].transaction_id: f
        for f in result.findings
        if f.rule_id == "MISSING_APPROVAL"
    }
    assert missing_by_tx["TX_PRM_AFTER"].evidence_status == "CONTRADICTION"
    assert missing_by_tx["TX_PRM_AFTER"].priority == "P1"
    assert missing_by_tx["TX_PRM_ON"].evidence_status == "CORROBORATED"
    assert missing_by_tx["TX_PRM_ON"].priority == "P2"
    assert missing_by_tx["TX_LIC_VALID_HIST"].evidence_status == "CORROBORATED"
    assert missing_by_tx["TX_LIC_VALID_HIST"].priority == "P2"
    assert missing_by_tx["TX_LIC_ON_EXP"].evidence_status == "CORROBORATED"
    assert missing_by_tx["TX_LIC_ON_EXP"].priority == "P2"
    assert missing_by_tx["TX_LIC_AFTER_EXP"].evidence_status == "CONTRADICTION"
    assert missing_by_tx["TX_LIC_AFTER_EXP"].priority == "P1"
    assert missing_by_tx["TX_MISSING_DATES"].evidence_status == "INCONCLUSIVE"
    assert missing_by_tx["TX_MISSING_DATES"].priority == "P2"


def test_unevaluated_optional_controls_omitted_on_oakridge_ledger(tmp_path: Path) -> None:
    """Blocker 5: ledgers lacking optional control columns must not report SELF_APPROVAL/PRE_PAYOUT_BANK_CHANGE as evaluated-clean."""
    ledger = load_ledger(OAKRIDGE_DIR / "ledger.csv", OAKRIDGE_POLICY)
    result = run_audit(ledger, OAKRIDGE_POLICY)

    assert "SELF_APPROVAL" not in result.rules_evaluated
    assert "PRE_PAYOUT_BANK_CHANGE" not in result.rules_evaluated

    payload = build_findings_payload(ledger, OAKRIDGE_POLICY, result)
    validate_findings_payload(payload)
    json_out = render_json(payload)
    md_out = render_markdown(payload)
    html_out = render_html(payload)
    prompt_out = generate_board_prompt(payload)

    for surface in (json_out, md_out, html_out, prompt_out):
        assert "SELF_APPROVAL" not in surface
        assert "PRE_PAYOUT_BANK_CHANGE" not in surface

    # Partial optional columns: entered_by alone (without approved_by) still omits SELF_APPROVAL.
    partial_csv = _write_csv(
        tmp_path / "partial.csv",
        "date,transaction_id,vendor,invoice_id,amount,category,fund,payment_method,approval_id,project_id,entered_by,bank_account_changed_date",
        [
            "2025-05-10,TX1,Vendor A,INV-1,500.00,general_maintenance,operating,ach,BD-1,,acct_a,",
        ],
    )
    partial_res = run_audit(load_ledger(partial_csv, OAKRIDGE_POLICY), OAKRIDGE_POLICY)
    assert "SELF_APPROVAL" not in partial_res.rules_evaluated
    assert "PRE_PAYOUT_BANK_CHANGE" in partial_res.rules_evaluated


def test_future_issued_permit_not_masked_by_earlier_effective_date(tmp_path: Path) -> None:
    """Round 2 Blocker 1: effective_date must not mask a later issued_date on permits."""
    ledger_path = _write_csv(
        tmp_path / "ledger.csv",
        "date,transaction_id,vendor,invoice_id,amount,category,fund,payment_method,approval_id,project_id",
        [
            "2025-04-19,TX_BEFORE_ISSUED,Future Issued Co,INV-1,3200.00,general_maintenance,operating,check,,",
            "2025-04-20,TX_ON_ISSUED,Future Issued Co,INV-2,3200.00,general_maintenance,operating,check,,",
            "2025-04-19,TX_BEFORE_EFF,Future Eff Co,INV-3,3200.00,general_maintenance,operating,check,,",
        ],
    )
    vendors_path = _write_csv(
        tmp_path / "vendors.csv",
        "vendor,jurisdiction,entity_id,license_id,permit_id,requires_license,requires_permit",
        [
            "Future Issued Co,US-CA,,,PRM-LATE-ISSUE,false,true",
            "Future Eff Co,US-CA,,,PRM-LATE-EFF,false,true",
        ],
    )
    snap_dir = tmp_path / "snapshots"
    snap_dir.mkdir()
    (snap_dir / "permits.json").write_text(
        json.dumps(
            {
                "snapshot_type": "municipal_permits",
                "as_of_date": "2025-12-31",
                "source": "Synthetic Permits",
                "records": [
                    {
                        "permit_id": "PRM-LATE-ISSUE",
                        "jurisdiction": "US-CA",
                        "business_name": "Future Issued Co",
                        "status": "issued",
                        "effective_date": "2025-01-01",
                        "issued_date": "2025-04-20",
                        "expiration_date": "2025-06-01",
                    },
                    {
                        "permit_id": "PRM-LATE-EFF",
                        "jurisdiction": "US-CA",
                        "business_name": "Future Eff Co",
                        "status": "issued",
                        "effective_date": "2025-04-20",
                        "issued_date": "2025-01-01",
                        "expiration_date": "2025-06-01",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    ledger = load_ledger(ledger_path, OAKRIDGE_POLICY)
    result = apply_corroboration(
        ledger,
        OAKRIDGE_POLICY,
        run_audit(ledger, OAKRIDGE_POLICY),
        load_vendor_registry(vendors_path),
        load_snapshots(snap_dir),
    )

    missing_by_tx = {
        f.evidence[0].transaction_id: f
        for f in result.findings
        if f.rule_id == "MISSING_APPROVAL"
    }
    assert missing_by_tx["TX_BEFORE_ISSUED"].evidence_status == "CONTRADICTION"
    assert missing_by_tx["TX_BEFORE_ISSUED"].priority == "P1"
    assert any("not yet issued until 2025-04-20" in n for n in missing_by_tx["TX_BEFORE_ISSUED"].corroboration_notes)

    assert missing_by_tx["TX_ON_ISSUED"].evidence_status == "CORROBORATED"
    assert missing_by_tx["TX_ON_ISSUED"].priority == "P2"

    assert missing_by_tx["TX_BEFORE_EFF"].evidence_status == "CONTRADICTION"
    assert missing_by_tx["TX_BEFORE_EFF"].priority == "P1"
    assert any("not yet effective until 2025-04-20" in n for n in missing_by_tx["TX_BEFORE_EFF"].corroboration_notes)

    standalone_permits = [f for f in result.findings if f.rule_id == "PERMIT_NOT_CORROBORATED"]
    assert {f.evidence[0].transaction_id for f in standalone_permits} == {
        "TX_BEFORE_ISSUED",
        "TX_BEFORE_EFF",
    }


def test_undated_adverse_statuses_and_future_clear_exclusion_return_inconclusive(
    tmp_path: Path,
) -> None:
    """Round 2 Blocker 2: undated void/adverse permits and out-of-range clear exclusions must return INCONCLUSIVE."""
    ledger_path = _write_csv(
        tmp_path / "ledger.csv",
        "date,transaction_id,vendor,invoice_id,amount,category,fund,payment_method,approval_id,project_id",
        [
            "2025-04-19,TX_VOID,Void Permit Co,INV-1,3200.00,general_maintenance,operating,check,,",
            "2025-04-19,TX_DENIED,Denied Permit Co,INV-2,3200.00,general_maintenance,operating,check,,",
            "2025-04-19,TX_CLEAR_FUTURE,Future Clear Co,INV-3,3200.00,general_maintenance,operating,check,,",
            "2025-04-19,TX_CLEAR_EXPIRED,Expired Clear Co,INV-4,3200.00,general_maintenance,operating,check,,",
            "2025-04-19,TX_CLEAR_UNDATED,Undated Clear Co,INV-5,3200.00,general_maintenance,operating,check,,",
            "2025-04-19,TX_CLEAR_VALID,Valid Clear Co,INV-6,3200.00,general_maintenance,operating,check,,",
        ],
    )
    vendors_path = _write_csv(
        tmp_path / "vendors.csv",
        "vendor,jurisdiction,entity_id,license_id,permit_id,requires_license,requires_permit",
        [
            "Void Permit Co,US-CA,,,PRM-VOID,false,true",
            "Denied Permit Co,US-CA,,,PRM-DENIED,false,true",
            "Future Clear Co,US-CA,CA-ENT-FUTURE,,,false,false",
            "Expired Clear Co,US-CA,CA-ENT-EXPIRED,,,false,false",
            "Undated Clear Co,US-CA,CA-ENT-UNDATED,,,false,false",
            "Valid Clear Co,US-CA,CA-ENT-VALID,,,false,false",
        ],
    )
    snap_dir = tmp_path / "snapshots"
    snap_dir.mkdir()
    (snap_dir / "permits.json").write_text(
        json.dumps(
            {
                "snapshot_type": "municipal_permits",
                "as_of_date": "2025-12-31",
                "source": "Synthetic Permits",
                "records": [
                    {
                        "permit_id": "PRM-VOID",
                        "jurisdiction": "US-CA",
                        "business_name": "Void Permit Co",
                        "status": "void",
                    },
                    {
                        "permit_id": "PRM-DENIED",
                        "jurisdiction": "US-CA",
                        "business_name": "Denied Permit Co",
                        "status": "denied",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    (snap_dir / "exclusions.json").write_text(
        json.dumps(
            {
                "snapshot_type": "public_exclusions",
                "as_of_date": "2025-12-31",
                "source": "Synthetic Exclusions",
                "records": [
                    {
                        "entity_id": "CA-ENT-FUTURE",
                        "jurisdiction": "US-CA",
                        "business_name": "Future Clear Co",
                        "status": "clear",
                        "effective_date": "2025-05-01",
                    },
                    {
                        "entity_id": "CA-ENT-EXPIRED",
                        "jurisdiction": "US-CA",
                        "business_name": "Expired Clear Co",
                        "status": "clear",
                        "effective_date": "2025-01-01",
                        "expiration_date": "2025-03-31",
                    },
                    {
                        "entity_id": "CA-ENT-UNDATED",
                        "jurisdiction": "US-CA",
                        "business_name": "Undated Clear Co",
                        "status": "clear",
                    },
                    {
                        "entity_id": "CA-ENT-VALID",
                        "jurisdiction": "US-CA",
                        "business_name": "Valid Clear Co",
                        "status": "clear",
                        "effective_date": "2025-01-01",
                        "expiration_date": "2025-12-31",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    ledger = load_ledger(ledger_path, OAKRIDGE_POLICY)
    result = apply_corroboration(
        ledger,
        OAKRIDGE_POLICY,
        run_audit(ledger, OAKRIDGE_POLICY),
        load_vendor_registry(vendors_path),
        load_snapshots(snap_dir),
    )

    # Zero standalone PERMIT_NOT_CORROBORATED or EXCLUSION_MATCH_REVIEW contradictions.
    assert {f.rule_id for f in result.findings} == {"MISSING_APPROVAL"}
    missing_by_tx = {f.evidence[0].transaction_id: f for f in result.findings}

    for tx_id in (
        "TX_VOID",
        "TX_DENIED",
        "TX_CLEAR_FUTURE",
        "TX_CLEAR_EXPIRED",
        "TX_CLEAR_UNDATED",
    ):
        assert missing_by_tx[tx_id].evidence_status == "INCONCLUSIVE", tx_id
        assert missing_by_tx[tx_id].priority == "P2", tx_id

    assert missing_by_tx["TX_CLEAR_VALID"].evidence_status == "CORROBORATED"
    assert missing_by_tx["TX_CLEAR_VALID"].priority == "P2"


def test_stale_snapshot_predating_transaction_returns_inconclusive(tmp_path: Path) -> None:
    """Round 2 Blocker 3: January snapshot evaluated against April transactions must return INCONCLUSIVE."""
    ledger_path = _write_csv(
        tmp_path / "ledger.csv",
        "date,transaction_id,vendor,invoice_id,amount,category,fund,payment_method,approval_id,project_id",
        [
            "2025-04-19,TX_MISSING_PRM,Missing Permit Co,INV-1,3200.00,general_maintenance,operating,check,,",
            "2025-04-19,TX_CLEAR_EXCL,Clear Excl Co,INV-2,3200.00,general_maintenance,operating,check,,",
            "2025-04-19,TX_OPEN_EXCL,Open Active Excl Co,INV-3,3200.00,general_maintenance,operating,check,,",
            "2025-04-19,TX_ABSENT_EXCL,Absent Excl Co,INV-4,3200.00,general_maintenance,operating,check,,",
            "2025-04-19,TX_LIC,Stale Lic Co,INV-5,3200.00,general_maintenance,operating,check,,",
        ],
    )
    vendors_path = _write_csv(
        tmp_path / "vendors.csv",
        "vendor,jurisdiction,entity_id,license_id,permit_id,requires_license,requires_permit",
        [
            "Missing Permit Co,US-CA,,,PRM-APRIL-NEW,false,true",
            "Clear Excl Co,US-CA,CA-ENT-CLEAR,,,false,false",
            "Open Active Excl Co,US-CA,CA-ENT-OPEN,,,false,false",
            "Absent Excl Co,US-CA,CA-ENT-ABSENT,,,false,false",
            "Stale Lic Co,US-CA,,LIC-STALE,,true,false",
        ],
    )
    snap_dir = tmp_path / "snapshots"
    snap_dir.mkdir()
    (snap_dir / "permits.json").write_text(
        json.dumps(
            {
                "snapshot_type": "municipal_permits",
                "as_of_date": "2025-01-15",
                "source": "Synthetic Stale Permits",
                "records": [
                    {
                        "permit_id": "PRM-JAN-OTHER",
                        "jurisdiction": "US-CA",
                        "business_name": "Other Co",
                        "status": "issued",
                        "issued_date": "2025-01-01",
                        "expiration_date": "2025-12-31",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (snap_dir / "exclusions.json").write_text(
        json.dumps(
            {
                "snapshot_type": "public_exclusions",
                "as_of_date": "2025-01-15",
                "source": "Synthetic Stale Exclusions",
                "records": [
                    {
                        "entity_id": "CA-ENT-CLEAR",
                        "jurisdiction": "US-CA",
                        "business_name": "Clear Excl Co",
                        "status": "clear",
                        "effective_date": "2024-01-01",
                    },
                    {
                        "entity_id": "CA-ENT-OPEN",
                        "jurisdiction": "US-CA",
                        "business_name": "Open Active Excl Co",
                        "status": "active",
                        "effective_date": "2024-06-01",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    (snap_dir / "licenses.json").write_text(
        json.dumps(
            {
                "snapshot_type": "contractor_licenses",
                "as_of_date": "2025-01-15",
                "source": "Synthetic Stale Licenses",
                "records": [
                    {
                        "license_id": "LIC-STALE",
                        "jurisdiction": "US-CA",
                        "business_name": "Stale Lic Co",
                        "status": "active",
                        "effective_date": "2024-01-01",
                        "expiration_date": "2027-01-01",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    ledger = load_ledger(ledger_path, OAKRIDGE_POLICY)
    result = apply_corroboration(
        ledger,
        OAKRIDGE_POLICY,
        run_audit(ledger, OAKRIDGE_POLICY),
        load_vendor_registry(vendors_path),
        load_snapshots(snap_dir),
    )

    # No false contradictions, no false clearances, and no false P0/P1 escalations.
    assert {f.rule_id for f in result.findings} == {"MISSING_APPROVAL"}
    missing_by_tx = {f.evidence[0].transaction_id: f for f in result.findings}
    for tx_id in (
        "TX_MISSING_PRM",
        "TX_CLEAR_EXCL",
        "TX_OPEN_EXCL",
        "TX_ABSENT_EXCL",
        "TX_LIC",
    ):
        finding = missing_by_tx[tx_id]
        assert finding.evidence_status == "INCONCLUSIVE", tx_id
        assert finding.priority == "P2", tx_id
        assert any("predates transaction date 2025-04-19" in n for n in finding.corroboration_notes), tx_id
