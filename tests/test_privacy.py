"""Tests proving offline execution and the strict findings-only privacy boundary."""

import json
from pathlib import Path
import socket
import pytest

from civic_ledger.cli import main
from civic_ledger.explain import (
    PrivacyBoundaryError,
    generate_board_prompt,
    load_validated_findings,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
LEDGER_PATH = REPO_ROOT / "examples" / "oakridge-hoa" / "ledger.csv"


def test_demo_succeeds_with_networking_disabled(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def _no_network(*args, **kwargs):
        raise RuntimeError("Network access is forbidden during offline audit")

    monkeypatch.setattr(socket, "socket", _no_network)
    out_dir = tmp_path / "offline-demo"
    assert main(["demo", "--out", str(out_dir)]) == 0
    assert (out_dir / "audit_findings.json").is_file()
    assert (out_dir / "audit_report.md").is_file()


def test_explain_accepts_validated_findings_and_cites_all_ids(tmp_path: Path) -> None:
    out_dir = tmp_path / "demo"
    assert main(["demo", "--out", str(out_dir)]) == 0
    findings_path = out_dir / "audit_findings.json"
    prompt_path = out_dir / "board_prompt.txt"

    assert main(["explain", str(findings_path), "--out", str(prompt_path)]) == 0
    prompt = prompt_path.read_text(encoding="utf-8")
    payload = json.loads(findings_path.read_text(encoding="utf-8"))

    assert "NEVER accuse anyone of fraud" in prompt
    for finding in payload["findings"]:
        assert finding["finding_id"] in prompt


def test_explain_rejects_raw_csv_ledger() -> None:
    with pytest.raises(PrivacyBoundaryError, match="non-JSON"):
        load_validated_findings(LEDGER_PATH)


def test_explain_rejects_unexpected_fields(tmp_path: Path) -> None:
    out_dir = tmp_path / "demo"
    assert main(["demo", "--out", str(out_dir)]) == 0
    payload = json.loads((out_dir / "audit_findings.json").read_text(encoding="utf-8"))

    # Injecting raw ledger rows or extra sensitive fields must be rejected
    tampered_top = dict(payload)
    tampered_top["raw_ledger_rows"] = ["sensitive"]
    tampered_path = tmp_path / "tampered.json"
    tampered_path.write_text(json.dumps(tampered_top), encoding="utf-8")
    with pytest.raises(PrivacyBoundaryError, match="unexpected top-level fields"):
        load_validated_findings(tampered_path)

    tampered_ev = json.loads((out_dir / "audit_findings.json").read_text(encoding="utf-8"))
    tampered_ev["findings"][0]["evidence"][0]["bank_account_number"] = "123456789"
    with pytest.raises(PrivacyBoundaryError, match="unexpected fields"):
        generate_board_prompt(tampered_ev)

    # Injecting nested raw_ledger_rows inside calculation must also be rejected
    tampered_calc = json.loads((out_dir / "audit_findings.json").read_text(encoding="utf-8"))
    tampered_calc["findings"][0]["calculation"]["raw_ledger_rows"] = ["sensitive"]
    with pytest.raises(PrivacyBoundaryError, match="calculation has unexpected fields"):
        generate_board_prompt(tampered_calc)

    # Injecting wrong type into an allowed numeric calculation field must be rejected
    tampered_type = json.loads((out_dir / "audit_findings.json").read_text(encoding="utf-8"))
    missing_approval = next(
        f for f in tampered_type["findings"] if f["rule_id"] == "MISSING_APPROVAL"
    )
    missing_approval["calculation"]["observed_cents"] = ["RAW_ROW"]
    with pytest.raises(PrivacyBoundaryError, match="observed_cents must be int"):
        generate_board_prompt(tampered_type)

    # Injecting nested object inside allowed evidence.description must be rejected
    tampered_desc = json.loads((out_dir / "audit_findings.json").read_text(encoding="utf-8"))
    tampered_desc["findings"][0]["evidence"][0]["description"] = {"raw_rows": ["secret"]}
    with pytest.raises(PrivacyBoundaryError, match="description must be str"):
        generate_board_prompt(tampered_desc)

    # Trailing newline on 64-char SHA-256 hash must be rejected
    tampered_hash = json.loads((out_dir / "audit_findings.json").read_text(encoding="utf-8"))
    tampered_hash["ledger_sha256"] = tampered_hash["ledger_sha256"] + "\n"
    with pytest.raises(PrivacyBoundaryError, match="64-char hex SHA-256"):
        generate_board_prompt(tampered_hash)
