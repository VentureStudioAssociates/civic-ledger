"""Command-line interface for Civic Ledger."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

from civic_ledger import __version__
from civic_ledger.adapters import (
    AUDIT_PROFILES,
    AdapterError,
    SUPPORTED_PROFILES,
    format_dry_run_summary,
    ingest_ledger,
    normalize_export,
    render_import_receipt_json,
)
from civic_ledger.config import ConfigError, load_policy
from civic_ledger.corroboration import (
    CorroborationError,
    apply_corroboration,
    load_snapshots,
    load_vendor_registry,
)
from civic_ledger.explain import (
    PrivacyBoundaryError,
    generate_board_prompt,
    load_validated_findings,
)
from civic_ledger.ledger import LedgerValidationError, load_ledger
from civic_ledger.report import build_findings_payload, render_html, render_json, render_markdown
from civic_ledger.rules import run_audit

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_POLICY_PATH = REPO_ROOT / "rules" / "default.toml"
DEMO_LEDGER_PATH = REPO_ROOT / "examples" / "oakridge-hoa" / "ledger.csv"


def _cmd_validate(args: argparse.Namespace) -> int:
    policy = load_policy(Path(args.config))
    ledger = load_ledger(Path(args.ledger), policy)
    fund_counts = ", ".join(
        f"{f}: {sum(1 for t in ledger.transactions if t.fund == f)}"
        for f in sorted(policy.funds)
    )
    print(
        f"VALID: {len(ledger.transactions)} rows checked "
        f"({fund_counts}) | sha256={ledger.ledger_sha256[:12]}"
    )
    return 0


def _cmd_normalize(args: argparse.Namespace) -> int:
    policy = load_policy(Path(args.config))
    mapping_path = Path(args.mapping) if args.mapping else None
    count = normalize_export(
        input_path=Path(args.input),
        output_path=Path(args.out),
        profile=args.profile,
        policy=policy,
        mapping_path=mapping_path,
    )
    print(f"NORMALIZED ({args.profile}): wrote {count} canonical rows to {args.out}")
    return 0


def _run_audit_pipeline(
    ledger_path: Path,
    config_path: Path,
    out_dir: Path,
    fmt: str,
    fail_on_findings: bool,
    profile: str = "canonical",
    mapping_path: Path | None = None,
    dry_run: bool = False,
    vendors_path: Path | None = None,
    snapshots_dir: Path | None = None,
) -> int:
    if (vendors_path is None) != (snapshots_dir is None):
        raise CorroborationError(
            "Offline corroboration requires both --vendors and --snapshots together"
        )

    policy = load_policy(config_path)
    ledger, receipt = ingest_ledger(
        input_path=ledger_path,
        policy=policy,
        profile=profile,
        mapping_path=mapping_path,
    )

    if dry_run:
        print(format_dry_run_summary(receipt))
        return 0

    result = run_audit(ledger, policy)
    if vendors_path is not None and snapshots_dir is not None:
        registry = load_vendor_registry(vendors_path)
        snapshots = load_snapshots(snapshots_dir)
        result = apply_corroboration(ledger, policy, result, registry, snapshots)

    payload = build_findings_payload(ledger, policy, result)

    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    html_path: Path | None = None

    if fmt in ("json", "both", "all"):
        json_path = out_dir / "audit_findings.json"
        json_path.write_text(render_json(payload), encoding="utf-8")
        written.append(json_path)

    if fmt in ("markdown", "both", "all"):
        md_path = out_dir / "audit_report.md"
        md_path.write_text(render_markdown(payload), encoding="utf-8")
        written.append(md_path)

    if fmt in ("html", "all"):
        html_path = out_dir / "audit_report.html"
        html_path.write_text(render_html(payload), encoding="utf-8")
        written.append(html_path)

    if receipt.profile != "canonical" or mapping_path is not None:
        receipt_path = out_dir / "import_report.json"
        receipt_path.write_text(render_import_receipt_json(receipt), encoding="utf-8")
        written.append(receipt_path)

    print(
        f"Civic Ledger v{__version__} | Policy: {policy.name} | Profile: {receipt.profile} | "
        f"Rows: {len(ledger.transactions)} | Rules: {len(result.rules_evaluated)} | "
        f"Findings: {len(result.findings)} | Skipped: {len(result.skipped_checks)}"
    )
    for finding in result.findings:
        rows = ", ".join(str(ev.row) for ev in finding.evidence if ev.role == "flagged")
        print(
            f"  - [{finding.priority} | {finding.evidence_status}] "
            f"[{finding.rule_id}] {finding.finding_id} (CSV line {rows})"
        )
    for path in written:
        print(f"Wrote: {path}")
    if html_path is not None:
        print(f"Open offline board packet in any browser: {html_path}")

    if fail_on_findings and result.findings:
        return 1
    return 0


def _cmd_audit(args: argparse.Namespace) -> int:
    return _run_audit_pipeline(
        ledger_path=Path(args.ledger),
        config_path=Path(args.config),
        out_dir=Path(args.out),
        fmt=args.format,
        fail_on_findings=args.fail_on_findings,
        profile=args.profile,
        mapping_path=Path(args.mapping) if args.mapping else None,
        dry_run=args.dry_run,
        vendors_path=Path(args.vendors) if args.vendors else None,
        snapshots_dir=Path(args.snapshots) if args.snapshots else None,
    )


def _cmd_demo(args: argparse.Namespace) -> int:
    return _run_audit_pipeline(
        ledger_path=DEMO_LEDGER_PATH,
        config_path=DEFAULT_POLICY_PATH,
        out_dir=Path(args.out),
        fmt="all",
        fail_on_findings=False,
        profile="canonical",
    )


def _cmd_explain(args: argparse.Namespace) -> int:
    payload = load_validated_findings(Path(args.findings))
    prompt = generate_board_prompt(payload)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(prompt, encoding="utf-8")
        print(
            f"Wrote findings-only board prompt ({len(payload['findings'])} findings) to {out_path}"
        )
    else:
        sys.stdout.write(prompt)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="civic-ledger",
        description="Local-first financial self-auditing for small organizations.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_demo = sub.add_parser("demo", help="Run the complete offline Oakridge HOA demonstration.")
    p_demo.add_argument(
        "--out",
        default="audit-output",
        help="Output directory for JSON, Markdown, and HTML reports (default: audit-output).",
    )
    p_demo.set_defaults(func=_cmd_demo)

    p_val = sub.add_parser("validate", help="Validate a canonical ledger CSV against a policy.")
    p_val.add_argument("ledger", help="Path to canonical ledger CSV.")
    p_val.add_argument(
        "--config",
        default=str(DEFAULT_POLICY_PATH),
        help="Path to TOML policy file (default: rules/default.toml).",
    )
    p_val.set_defaults(func=_cmd_validate)

    p_norm = sub.add_parser(
        "normalize",
        help="Normalize a QuickBooks Online or AppFolio HOA CSV export to canonical schema.",
    )
    p_norm.add_argument("input", help="Path to source accounting export CSV.")
    p_norm.add_argument(
        "--profile",
        required=True,
        choices=sorted(SUPPORTED_PROFILES),
        help="Accounting export profile.",
    )
    p_norm.add_argument(
        "--config",
        default=str(DEFAULT_POLICY_PATH),
        help="Path to TOML policy file (default: rules/default.toml).",
    )
    p_norm.add_argument(
        "--mapping",
        help="Optional TOML column/category/fund override file.",
    )
    p_norm.add_argument("--out", required=True, help="Output path for canonical ledger CSV.")
    p_norm.set_defaults(func=_cmd_normalize)

    p_audit = sub.add_parser("audit", help="Run deterministic self-audit rules on a ledger CSV.")
    p_audit.add_argument("ledger", help="Path to canonical or accounting export CSV.")
    p_audit.add_argument(
        "--profile",
        choices=sorted(AUDIT_PROFILES),
        default="auto",
        help="Input CSV format profile (default: auto).",
    )
    p_audit.add_argument(
        "--mapping",
        help="Optional TOML column/category/fund override file for external exports.",
    )
    p_audit.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate and print column/category mapping verification without writing files.",
    )
    p_audit.add_argument(
        "--config",
        default=str(DEFAULT_POLICY_PATH),
        help="Path to TOML policy file (default: rules/default.toml).",
    )
    p_audit.add_argument(
        "--out",
        default="audit-output",
        help="Output directory for reports (default: audit-output).",
    )
    p_audit.add_argument(
        "--format",
        choices=("json", "markdown", "html", "both", "all"),
        default="all",
        help="Output format (default: all = json + markdown + html; 'both' = json + markdown).",
    )
    p_audit.add_argument(
        "--vendors",
        help="Optional local vendor registry CSV for opt-in offline public-record corroboration.",
    )
    p_audit.add_argument(
        "--snapshots",
        help="Optional directory of offline public-record JSON snapshots (licenses/permits/exclusions).",
    )
    p_audit.add_argument(
        "--fail-on-findings",
        action="store_true",
        help="Exit with status 1 if any findings are flagged.",
    )
    p_audit.set_defaults(func=_cmd_audit)

    p_exp = sub.add_parser(
        "explain",
        help="Generate a findings-only board-briefing prompt for Ollama or any local/BYO LLM.",
    )
    p_exp.add_argument("findings", help="Path to validated audit_findings.json.")
    p_exp.add_argument(
        "--out",
        help="Optional output path for prompt text (prints to stdout if omitted).",
    )
    p_exp.set_defaults(func=_cmd_explain)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (
        ConfigError,
        LedgerValidationError,
        AdapterError,
        CorroborationError,
        PrivacyBoundaryError,
    ) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
