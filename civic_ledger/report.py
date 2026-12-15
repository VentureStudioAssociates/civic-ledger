"""Deterministic JSON and board-readable Markdown report generation."""

from __future__ import annotations

from collections import Counter
import json

from civic_ledger import SCHEMA_VERSION, __version__
from civic_ledger.config import AuditPolicy
from civic_ledger.ledger import LoadedLedger, format_cents
from civic_ledger.rules import AuditResult, RULE_ORDER


def build_findings_payload(
    ledger: LoadedLedger,
    policy: AuditPolicy,
    result: AuditResult,
) -> dict:
    """Build the authoritative machine-readable findings dictionary.

    Intentionally omits timestamps, machine paths, and environment-dependent metadata
    so identical inputs always produce byte-identical output.
    """
    return {
        "schema_version": SCHEMA_VERSION,
        "engine_version": __version__,
        "policy_name": policy.name,
        "policy_version": policy.version,
        "currency": policy.currency,
        "ledger_sha256": ledger.ledger_sha256,
        "policy_sha256": policy.policy_sha256,
        "rows_checked": len(ledger.transactions),
        "rules_evaluated": list(result.rules_evaluated),
        "findings": [finding.to_dict() for finding in result.findings],
        "skipped_checks": [skip.to_dict() for skip in result.skipped_checks],
    }


def render_json(payload: dict) -> str:
    """Serialize findings payload with deterministic formatting and trailing newline."""
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def _escape_md(text: str) -> str:
    return text.replace("|", "\\|").strip()


def render_markdown(payload: dict) -> str:
    """Render a deterministic, volunteer-board-readable Markdown audit report."""
    findings = payload["findings"]
    skipped = payload["skipped_checks"]
    counts = Counter(f["rule_id"] for f in findings)

    lines: list[str] = [
        "# Civic Ledger Self-Audit Report",
        "",
        "> **How to read this report:** Every item below is a deterministic prompt for human "
        "review generated entirely offline with zero AI math. A finding is a question for the "
        "board or treasurer to verify against source invoices and minutes — never a conclusion "
        "of wrongdoing.",
        "",
        "## Audit Provenance",
        "",
        "| Field | Value |",
        "|---|---|",
        f"| Engine | `civic-ledger` v{payload['engine_version']} (schema {payload['schema_version']}) |",
        f"| Policy | `{payload['policy_name']}` (v{payload['policy_version']}) |",
        f"| Rows Checked | {payload['rows_checked']} |",
        f"| Findings Flagged | {len(findings)} |",
        f"| Skipped Checks | {len(skipped)} |",
        f"| Ledger SHA-256 | `{payload['ledger_sha256']}` |",
        f"| Policy SHA-256 | `{payload['policy_sha256']}` |",
        "",
        "## Summary by Rule",
        "",
        "| Rule | Findings | Status |",
        "|---|---:|---|",
    ]

    for rule_id in RULE_ORDER:
        c = counts.get(rule_id, 0)
        status = "Needs review" if c > 0 else "No findings"
        lines.append(f"| `{rule_id}` | {c} | {status} |")

    lines.append("")
    lines.append("## Findings for Board Review")
    lines.append("")

    if not findings:
        lines.append("No transactions triggered any configured policy rule.")
        lines.append("")
    else:
        for idx, finding in enumerate(findings, start=1):
            lines.append(f"### {idx}. `{finding['finding_id']}` (`{finding['rule_id']}`)")
            lines.append("")
            lines.append(f"**Rationale:** {finding['rationale']}")
            lines.append("")
            lines.append(f"**Review question:** {finding['review_question']}")
            lines.append("")
            lines.append(
                "| CSV Line | Role | Tx ID | Date | Vendor | Invoice | Amount | Fund | Category | Description |"
            )
            lines.append("|---:|---|---|---|---|---|---:|---|---|---|")
            for ev in finding["evidence"]:
                desc = _escape_md(ev.get("description", "")) or "—"
                inv = _escape_md(ev["invoice_id"]) or "—"
                lines.append(
                    f"| {ev['row']} | {ev['role']} | `{ev['transaction_id']}` | {ev['date']} | "
                    f"{_escape_md(ev['vendor'])} | {inv} | {format_cents(ev['amount_cents'])} | "
                    f"{ev['fund']} | `{ev['category']}` | {desc} |"
                )
            lines.append("")

    lines.append("## What Was Checked & Skipped")
    lines.append("")
    lines.append(
        "- **Rules evaluated:** " + ", ".join(f"`{r}`" for r in payload["rules_evaluated"])
    )
    if skipped:
        lines.append("- **Skipped checks:**")
        for item in skipped:
            lines.append(f"  - `{item['rule_id']}` ({item['scope']}): {item['reason']}")
    else:
        lines.append("- **Skipped checks:** None.")
    lines.append(
        "- **Human verification checklist:** Confirm original vendor invoices, check images or "
        "bank statements, and board meeting minutes before taking action on any flagged row."
    )
    lines.append("")

    return "\n".join(lines)
