# Civic Ledger Roadmap

*Licensed under CC BY 4.0 (see `LICENSE-DOCS`).*

## v0.1–v0.3 — Working Prototype & Backtest Suite (Current)
- Offline Python 3.11+ CLI with zero third-party runtime dependencies and exact integer-cent (`Decimal`) math.
- Deterministic audit rules with configurable TOML policies for both HOAs (`rules/default.toml`) and 501(c)(3) nonprofits (`rules/nonprofit.toml`).
- One-step QuickBooks Online and AppFolio HOA CSV import verification (`--profile auto`, `--dry-run`, cryptographic `import_report.json`, and declarative custom mappings).
- Self-contained offline interactive HTML board packet (`audit_report.html`) with hash-bound review dispositions (`Verified` / `Needs follow-up` / `Explained`) and exportable `review_notes.json`.
- Two-dimensional review prioritization (`P0`–`P3`) + opt-in offline public-record corroboration (`CORROBORATED` / `CONTRADICTION` / `INCONCLUSIVE`) and optional internal control-event checks (`SELF_APPROVAL`, `PRE_PAYOUT_BANK_CHANGE`).
- Synthetic Oakridge HOA (288 rows) and Riverbend Community Pantry 501(c)(3) (60 rows) fixtures plus a 7-scenario anonymized HOA fraud typology backtest suite & evaluation harness (`docs/BACKTEST.md`).
- Strict findings-only board briefing prompt generator (`civic-ledger explain`) for local LLMs (Ollama) or BYO-LLM workflows, plus anti-surveillance & data-minimization guardrails (`docs/PRIVACY.md`).
- Automated `pytest` suite covering rule boundaries, determinism, adapters, corroboration, backtests, and privacy boundary enforcement.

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

## Explicit Non-Goals (Out of Scope)
- Hosted SaaS, user accounts, cloud databases, or live bank-feed credentials.
- PDF/OCR statement scraping or multi-currency accounting.
- Black-box ML anomaly detection or automated accusations of misconduct.
