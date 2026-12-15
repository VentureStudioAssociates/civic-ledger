# Civic Ledger Roadmap

*Licensed under CC BY 4.0 (see `LICENSE-DOCS`).*

## v0.1 — Working Prototype (Current)
- Offline Python 3.11+ CLI with zero third-party runtime dependencies.
- Six deterministic audit rules with configurable TOML policies (`rules/default.toml`).
- QuickBooks Online and AppFolio HOA CSV export normalizers (`civic-ledger normalize`).
- Synthetic 288-row HOA fixture (`examples/oakridge-hoa/`) with independent ground truth (`expected_findings.json`) and pre-rendered Markdown report.
- Strict findings-only board briefing prompt generator (`civic-ledger explain`) for local LLMs (Ollama) or BYO-LLM workflows.
- Automated `pytest` suite covering rule boundaries, determinism, adapters, and privacy boundary enforcement.

## Q1 — Community Policies & Multi-Org Fixtures
- Community review of HOA, housing co-op, and 501(c)(3) nonprofit audit policy packs.
- Additional synthetic fixtures for housing co-ops and small nonprofits (grant-restriction drift, payroll/contractor checks).
- Declarative user-defined CSV column mapping configs beyond the built-in QuickBooks and AppFolio presets.
- Accessibility and plain-language improvements for non-accountant volunteer treasurers.

## Q2 — Local Pilots & Empirical Calibration
- Consent-based local pilots with volunteer HOA and nonprofit treasurers (all data stays on the organization's own machine).
- Empirical false-positive and recall evaluation on real-world anonymized/consented runs.
- Policy threshold calibration and reserve-study funding-adequacy checks.

## Q3 — Local Review Workflow & Citation-Checked Local LLM Adapter
- Local-only review interface and human disposition log (`verified`, `explained`, `follow_up_needed`) stored alongside audit provenance hashes.
- Optional local-model adapter (e.g., Ollama HTTP on `127.0.0.1`) with automated post-generation citation validation verifying every dollar figure and row number against `audit_findings.json`.

## Q4 — v1.0 Stable Interchange & Governance
- Stable `1.0` findings interchange schema.
- Community-maintained policy packs (CC BY 4.0) with transparent contributor governance.
- Independent third-party evaluation of rule precision and usability.

## Explicit Non-Goals (Out of Scope for v0.1)
- Hosted SaaS, user accounts, cloud databases, or live bank-feed credentials.
- PDF/OCR statement scraping or multi-currency accounting.
- Black-box ML anomaly detection or automated accusations of misconduct.
