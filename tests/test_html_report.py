"""Tests for offline interactive HTML board report rendering, CSP, XSS escaping, and coverage status."""

from pathlib import Path

from civic_ledger.config import load_policy
from civic_ledger.ledger import load_ledger
from civic_ledger.report import build_findings_payload, render_html, render_markdown
from civic_ledger.rules import run_audit

REPO_ROOT = Path(__file__).resolve().parent.parent
OAKRIDGE_POLICY = load_policy(REPO_ROOT / "rules" / "default.toml")
NONPROFIT_POLICY = load_policy(REPO_ROOT / "rules" / "nonprofit.toml")


def test_html_report_deterministic_offline_and_matches_committed_samples() -> None:
    for ledger_rel, html_rel, policy in (
        ("examples/oakridge-hoa/ledger.csv", "examples/oakridge-hoa/sample_audit_report.html", OAKRIDGE_POLICY),
        ("examples/riverbend-nonprofit/ledger.csv", "examples/riverbend-nonprofit/sample_audit_report.html", NONPROFIT_POLICY),
    ):
        ledger = load_ledger(REPO_ROOT / ledger_rel, policy)
        payload = build_findings_payload(ledger, policy, run_audit(ledger, policy))
        html_a = render_html(payload)
        html_b = render_html(payload)
        assert html_a == html_b
        assert html_a == (REPO_ROOT / html_rel).read_text(encoding="utf-8")
        # Strict offline CSP and zero external asset URLs
        assert "Content-Security-Policy" in html_a
        assert "default-src 'none'" in html_a
        assert "connect-src 'none'" in html_a
        assert "http://" not in html_a
        assert "https://" not in html_a
        assert "localStorage" not in html_a


def test_html_escapes_untrusted_strings_and_omits_descriptions(tmp_path: Path) -> None:
    csv_path = tmp_path / "xss.csv"
    csv_path.write_text(
        "date,transaction_id,vendor,invoice_id,amount,category,fund,payment_method,approval_id,project_id,description\n"
        '2025-05-01,TX1,"<script>alert(1)</script>",INV-1,3000.00,general_maintenance,operating,check,,,SECRET_MEMO_PII_12345\n',
        encoding="utf-8",
    )
    ledger = load_ledger(csv_path, OAKRIDGE_POLICY)
    payload = build_findings_payload(ledger, OAKRIDGE_POLICY, run_audit(ledger, OAKRIDGE_POLICY))
    out_html = render_html(payload)
    assert "<script>alert(1)</script>" not in out_html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in out_html
    # Transaction descriptions omitted from HTML board packet by default
    assert "SECRET_MEMO_PII_12345" not in out_html


def test_incomplete_coverage_surfaced_when_checks_skipped(tmp_path: Path) -> None:
    csv_path = tmp_path / "ambig.csv"
    csv_path.write_text(
        "date,transaction_id,vendor,invoice_id,amount,category,fund,payment_method,approval_id,project_id,description\n"
        "2025-01-01,TX1,Mgmt Co,M1,1000.00,management_fee,operating,ach,,,m1\n"
        "2025-01-15,TX2,Mgmt Co,M2,500.00,management_fee,operating,ach,,,m2\n",
        encoding="utf-8",
    )
    ledger = load_ledger(csv_path, OAKRIDGE_POLICY)
    payload = build_findings_payload(ledger, OAKRIDGE_POLICY, run_audit(ledger, OAKRIDGE_POLICY))
    md = render_markdown(payload)
    out_html = render_html(payload)
    assert "Incomplete coverage (1 skipped)" in md
    assert "Incomplete coverage (1 skipped)" in out_html
