"""Boundary and false-positive unit tests for all six deterministic audit rules."""

from dataclasses import replace
from pathlib import Path

from civic_ledger.config import load_policy
from civic_ledger.ledger import load_ledger
from civic_ledger.rules import run_audit

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_POLICY = load_policy(REPO_ROOT / "rules" / "default.toml")

HEADER = "date,transaction_id,vendor,invoice_id,amount,category,fund,payment_method,approval_id,project_id,description\n"


def _audit_rows(tmp_path: Path, rows: list[str], policy=DEFAULT_POLICY):
    p = tmp_path / "case.csv"
    p.write_text(HEADER + "\n".join(rows) + "\n", encoding="utf-8")
    ledger = load_ledger(p, policy)
    return run_audit(ledger, policy)


def test_dup_invoice_window_boundaries(tmp_path: Path) -> None:
    # Exactly 90 days apart -> flagged; 91 days apart -> clean; blank invoice -> clean
    res_hit = _audit_rows(
        tmp_path,
        [
            "2025-01-01,TX1,Acme Landscaping,INV-1,500.00,landscaping,operating,check,,,a",
            "2025-04-01,TX2,acme  landscaping,inv-1,500.00,landscaping,operating,ach,,,b",
        ],
    )
    assert [f.rule_id for f in res_hit.findings] == ["DUP_INVOICE"]

    res_miss = _audit_rows(
        tmp_path,
        [
            "2025-01-01,TX1,Acme Landscaping,INV-1,500.00,landscaping,operating,check,,,a",
            "2025-04-02,TX2,Acme Landscaping,INV-1,500.00,landscaping,operating,ach,,,b",
            "2025-01-05,TX3,Acme Landscaping,,500.00,landscaping,operating,check,,,blank inv",
            "2025-01-06,TX4,Acme Landscaping,,500.00,landscaping,operating,check,,,blank inv",
        ],
    )
    assert res_miss.findings == ()


def test_split_threshold_project_and_category_fallback(tmp_path: Path) -> None:
    # Primary project_id grouping: 7 days apart summing exactly $2,500.00 -> flagged
    res_proj = _audit_rows(
        tmp_path,
        [
            "2025-05-01,TX1,Vendor X,I1,1250.00,general_maintenance,operating,check,,PRJ-1,p1",
            "2025-05-08,TX2,Vendor X,I2,1250.00,general_maintenance,operating,check,,PRJ-1,p2",
        ],
    )
    assert len(res_proj.findings) == 1
    assert res_proj.findings[0].rule_id == "SPLIT_THRESHOLD"
    assert res_proj.findings[0].calculation["grouping_basis"] == "project_id"

    # Below threshold ($2,499.99) or 8 days apart -> clean
    res_clean = _audit_rows(
        tmp_path,
        [
            "2025-05-01,TX1,Vendor X,I1,1250.00,general_maintenance,operating,check,,PRJ-1,p1",
            "2025-05-08,TX2,Vendor X,I2,1249.99,general_maintenance,operating,check,,PRJ-1,p2",
            "2025-06-01,TX3,Vendor Y,I3,1400.00,general_maintenance,operating,check,,PRJ-2,p1",
            "2025-06-09,TX4,Vendor Y,I4,1400.00,general_maintenance,operating,check,,PRJ-2,p2",
        ],
    )
    assert res_clean.findings == ()

    # Blank project_id fallback to (vendor, category) when enabled
    fallback_rows = [
        "2025-05-01,TX1,Vendor Z,I1,1300.00,general_maintenance,operating,check,,,p1",
        "2025-05-04,TX2,Vendor Z,I2,1300.00,general_maintenance,operating,check,,,p2",
    ]
    res_fb = _audit_rows(tmp_path, fallback_rows)
    assert len(res_fb.findings) == 1
    assert res_fb.findings[0].calculation["grouping_basis"] == "vendor_category_fallback"

    # Excluded category (utilities) does not trigger fallback
    res_util = _audit_rows(
        tmp_path,
        [
            "2025-05-01,TX1,Power Co,I1,1300.00,utilities,operating,ach,,,u1",
            "2025-05-04,TX2,Power Co,I2,1300.00,utilities,operating,ach,,,u2",
        ],
    )
    assert res_util.findings == ()

    # Disabled fallback ignores blank project_id
    strict_policy = replace(DEFAULT_POLICY, split_fallback_to_category=False)
    res_strict = _audit_rows(tmp_path, fallback_rows, policy=strict_policy)
    assert res_strict.findings == ()


def test_reserve_drift_boundaries(tmp_path: Path) -> None:
    res = _audit_rows(
        tmp_path,
        [
            "2025-03-01,TX1,Vendor A,I1,1000.00,capital_repair,reserve,check,BD-1,,ok",
            "2025-03-02,TX2,Transfer,I2,3000.00,internal_transfer,reserve,transfer,,,ok",
            "2025-03-03,TX3,Vendor B,I3,800.00,landscaping,reserve,ach,,,drift",
        ],
    )
    assert [f.finding_id for f in res.findings] == ["RESERVE_DRIFT-TX3"]


def test_fee_spike_boundaries_and_ambiguous_skip(tmp_path: Path) -> None:
    # Exactly 125% ($1,250 vs $1,000) -> NOT > 125%, clean. $1,251 -> flagged.
    res_exact = _audit_rows(
        tmp_path,
        [
            "2025-01-01,TX1,Mgmt Co,M1,1000.00,management_fee,operating,ach,,,m1",
            "2025-02-01,TX2,Mgmt Co,M2,1000.00,management_fee,operating,ach,,,m2",
            "2025-03-01,TX3,Mgmt Co,M3,1000.00,management_fee,operating,ach,,,m3",
            "2025-04-01,TX4,Mgmt Co,M4,1250.00,management_fee,operating,ach,,,m4",
        ],
    )
    assert res_exact.findings == ()

    res_hit = _audit_rows(
        tmp_path,
        [
            "2025-01-01,TX1,Mgmt Co,M1,1000.00,management_fee,operating,ach,,,m1",
            "2025-02-01,TX2,Mgmt Co,M2,1000.00,management_fee,operating,ach,,,m2",
            "2025-03-01,TX3,Mgmt Co,M3,1000.00,management_fee,operating,ach,,,m3",
            "2025-04-01,TX4,Mgmt Co,M4,1251.00,management_fee,operating,ach,,,m4",
        ],
    )
    assert [f.rule_id for f in res_hit.findings] == ["FEE_SPIKE"]
    assert len(res_hit.findings[0].evidence) == 4  # 3 baseline + 1 flagged

    # Ambiguous month with 2 fee entries -> recorded in skipped_checks
    res_skip = _audit_rows(
        tmp_path,
        [
            "2025-01-01,TX1,Mgmt Co,M1,1000.00,management_fee,operating,ach,,,m1",
            "2025-01-15,TX2,Mgmt Co,M1B,500.00,management_fee,operating,ach,,,m1b",
        ],
    )
    assert len(res_skip.skipped_checks) == 1
    assert res_skip.skipped_checks[0].rule_id == "FEE_SPIKE"

    # Even baseline_months exact doubled-integer median (400.02 & 400.03 -> median 400.025;
    # 125% = 500.03125, so $500.03 must NOT flag, while $500.04 MUST flag).
    even_policy = replace(DEFAULT_POLICY, fee_spike_baseline_months=2)
    res_even_clean = _audit_rows(
        tmp_path,
        [
            "2025-01-01,TX1,Mgmt Co,M1,400.02,management_fee,operating,ach,,,m1",
            "2025-02-01,TX2,Mgmt Co,M2,400.03,management_fee,operating,ach,,,m2",
            "2025-03-01,TX3,Mgmt Co,M3,500.03,management_fee,operating,ach,,,m3",
        ],
        policy=even_policy,
    )
    assert res_even_clean.findings == ()

    res_even_hit = _audit_rows(
        tmp_path,
        [
            "2025-01-01,TX1,Mgmt Co,M1,400.02,management_fee,operating,ach,,,m1",
            "2025-02-01,TX2,Mgmt Co,M2,400.03,management_fee,operating,ach,,,m2",
            "2025-03-01,TX3,Mgmt Co,M3,500.04,management_fee,operating,ach,,,m3",
        ],
        policy=even_policy,
    )
    assert [f.rule_id for f in res_even_hit.findings] == ["FEE_SPIKE"]


def test_missing_approval_boundaries(tmp_path: Path) -> None:
    res = _audit_rows(
        tmp_path,
        [
            "2025-04-01,TX1,Vendor A,I1,2499.99,general_maintenance,operating,check,,,below",
            "2025-04-02,TX2,Vendor B,I2,2500.00,general_maintenance,operating,check,,,at-threshold",
            "2025-04-03,TX3,Vendor C,I3,2500.00,general_maintenance,operating,check,BD-2025-09,,approved",
            "2025-04-04,TX4,Transfer,I4,5000.00,internal_transfer,operating,transfer,,,exempt",
        ],
    )
    assert [f.finding_id for f in res.findings] == ["MISSING_APPROVAL-TX2"]


def test_round_number_repeat_boundaries(tmp_path: Path) -> None:
    # 3 unapproved $500 payments within 30 days -> flagged
    res_hit = _audit_rows(
        tmp_path,
        [
            "2025-09-01,TX1,Handyman,H1,500.00,general_maintenance,operating,check,,,h1",
            "2025-09-15,TX2,Handyman,H2,500.00,general_maintenance,operating,check,,,h2",
            "2025-10-01,TX3,Handyman,H3,500.00,general_maintenance,operating,check,,,h3",
        ],
    )
    assert [f.rule_id for f in res_hit.findings] == ["ROUND_NUMBER_REPEAT"]

    # 31 days apart or $400 (<$500) or $550 (not multiple of $100) or utilities -> clean
    res_clean = _audit_rows(
        tmp_path,
        [
            "2025-09-01,TX1,Handyman,H1,400.00,general_maintenance,operating,check,,,too small",
            "2025-09-10,TX2,Handyman,H2,400.00,general_maintenance,operating,check,,,too small",
            "2025-09-20,TX3,Handyman,H3,400.00,general_maintenance,operating,check,,,too small",
            "2025-09-01,TX4,Handyman2,H4,550.00,general_maintenance,operating,check,,,not mult 100",
            "2025-09-10,TX5,Handyman2,H5,550.00,general_maintenance,operating,check,,,not mult 100",
            "2025-09-20,TX6,Handyman2,H6,550.00,general_maintenance,operating,check,,,not mult 100",
            "2025-09-01,TX7,Trash Co,U1,600.00,utilities,operating,ach,,,excluded cat",
            "2025-09-10,TX8,Trash Co,U2,600.00,utilities,operating,ach,,,excluded cat",
            "2025-09-20,TX9,Trash Co,U3,600.00,utilities,operating,ach,,,excluded cat",
        ],
    )
    assert res_clean.findings == ()
