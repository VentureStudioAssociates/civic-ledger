# Civic Ledger

**Local-first financial self-auditing for the organizations we run together.**

Civic Ledger is a zero-dependency Python CLI and offline board-review toolkit that helps volunteer treasurers and boards of small organizations—HOAs, housing co-ops, and 501(c)(3) nonprofits—independently verify both **what their accounting software exported** and **whether internal financial controls held**, completely offline at **$0 cost**.

- **Zero AI math:** All deterministic accounting, internal-control, and offline public-record corroboration checks run in pure Python using exact integer-cent arithmetic (`Decimal`) and configurable TOML policies.
- **Two-dimensional review prioritization (`P0`–`P3` + Evidence Status):** Every finding carries both a review priority (`P0`–`P3`) and an offline corroboration status (`CORROBORATED`, `CONTRADICTION`, `INCONCLUSIVE`, `NOT_APPLICABLE`, `NOT_CHECKED`) across JSON, Markdown, and HTML outputs.
- **Offline interactive board packet (`audit_report.html`):** Single self-contained HTML file with zero external assets, strict CSP, interactive priority (`P0`–`P3`) / rule / status filters, hash-bound review dispositions (`Verified` / `Needs follow-up` / `Explained`), exportable `review_notes.json`, and printable PDF layout.
- **Trustworthy one-step imports (`--profile auto` + `import_report.json`):** Ingest QuickBooks Online or AppFolio exports directly with `--dry-run` mapping previews, fail-closed checks that refuse silent row drops or unmapped accounts, original source CSV line citations, and cryptographic import receipts.
- **Cross-sector by configuration:** One engine powers both HOAs (`rules/default.toml`) and 501(c)(3) nonprofits (`rules/nonprofit.toml`, monitoring `restricted_grant` funds) with zero code forks.
- **Anti-surveillance & data minimization by requirement:** Civic Ledger inspects organizational books and public business-entity records only—personal/family social-media harvesting, individual behavioral profiling, and automated personal "fraud scores" are permanently out of scope. See [`docs/PRIVACY.md`](docs/PRIVACY.md).
- **Privacy by construction:** Default audits make zero network calls. The optional AI bridge (`civic-ledger explain`) accepts *only* strictly schema-validated findings JSON—never raw ledgers or bank statements.

---

## Try It in 10 Seconds (Zero Install, Offline)

Requires Python 3.11+. No third-party packages, API keys, or internet access required.

```bash
git clone https://github.com/VentureStudioAssociates/civic-ledger.git
cd civic-ledger
python3 -m civic_ledger demo
# Open audit-output/audit_report.html in any browser (works completely offline)
```

Or inspect the pre-generated synthetic examples directly on GitHub:
- **Oakridge HOA (288 rows, 8 planted findings, 12 clean near-misses):**
  [Markdown Report](examples/oakridge-hoa/sample_audit_report.md) · [Offline HTML Board Packet](examples/oakridge-hoa/sample_audit_report.html) · [Planted Anomalies](examples/oakridge-hoa/ANOMALIES.md) · [Ground Truth JSON](examples/oakridge-hoa/expected_findings.json)
- **Riverbend Community Pantry 501(c)(3) (60 rows, 5 planted findings, restricted grant fund):**
  [Markdown Report](examples/riverbend-nonprofit/sample_audit_report.md) · [Offline HTML Board Packet](examples/riverbend-nonprofit/sample_audit_report.html) · [Planted Anomalies](examples/riverbend-nonprofit/ANOMALIES.md) · [Ground Truth JSON](examples/riverbend-nonprofit/expected_findings.json)

*Benchmark honesty:* The automated test suite verifies **100% detection and 0 false positives** across both published synthetic fixtures (8/8 Oakridge HOA, 5/5 Riverbend Nonprofit). Real-world accuracy on live organization ledgers is unevaluated and scheduled for Q2 consent-based local pilots.

---

## Why Independent Export Verification + Deterministic Controls Matter

Small organizations depend on commercial accounting software (QuickBooks, AppFolio) yet rarely have an independent way to verify what was exported, how accounts were classified, or whether internal controls held—without uploading sensitive member and vendor records to cloud AI wrappers.

| Approach | Export Transparency | Reproducibility | Raw Data Privacy | Cost |
|---|---|---|---|---|
| Upload ledger to cloud AI | None | Low (non-deterministic math) | Raw PII/vendor data leaves device | Per-token / SaaS fee |
| **Civic Ledger (Deterministic code + offline board packet)** | **Cryptographic `import_report.json` + `--dry-run`** | **Byte-identical JSON, Markdown & HTML** | **100% local; AI bridge sees only validated findings JSON** | **$0 offline** |

---

## CLI Usage

Install the `civic-ledger` command locally (optional):

```bash
pip install -e .
```

### 1. One-Step Import Verification & Direct Audit (QuickBooks / AppFolio)

Preview exactly how columns, accounts, and totals are mapped without writing any files:

```bash
civic-ledger audit examples/adapters/quickbooks_sample.csv --profile auto --dry-run
```

Run the full audit directly against a QuickBooks Online or AppFolio HOA export (preserving original source CSV line numbers and emitting `import_report.json`):

```bash
civic-ledger audit examples/adapters/quickbooks_sample.csv \
  --profile auto \
  --out audit-output/
```

Customize column names, account-to-category mappings, or fund names with a narrow declarative TOML file (see [`examples/adapters/custom_mapping.toml`](examples/adapters/custom_mapping.toml)):

```bash
civic-ledger audit my_export.csv \
  --profile quickbooks \
  --mapping examples/adapters/custom_mapping.toml \
  --config rules/default.toml \
  --out audit-output/
```

### 2. Run Against a Different Organization Policy (501(c)(3) Nonprofit)

```bash
civic-ledger audit examples/riverbend-nonprofit/ledger.csv \
  --config rules/nonprofit.toml \
  --out audit-output-nonprofit/
```

### 3. Opt-In Offline Public-Record Corroboration (v0.3)

Cross-check disbursements against local, offline public business-entity snapshots (contractor licenses, municipal permits, and public debarment/exclusion lists) with **zero network calls**. Matching is strictly by authoritative entity/license/permit ID + jurisdiction—name-only or ambiguous matches always return `INCONCLUSIVE` rather than false `CONTRADICTION` (see [`docs/PRIVACY.md`](docs/PRIVACY.md)).

```bash
civic-ledger audit examples/oakridge-hoa/ledger.csv \
  --vendors examples/oakridge-hoa/vendors.csv \
  --snapshots examples/oakridge-hoa/snapshots/ \
  --out audit-output-corroborated/
```

The Oakridge HOA demo fixtures demonstrate all three offline outcomes:
- **`P2 → P1` escalation on `CONTRADICTION`:** Ridgeway Electrical's split-threshold payments (`TX0110`, `TX0114`) against an expired contractor license (`CA-CSLB-774210`).
- **`CORROBORATED`:** Apex Roofing & Gutters (`TX0092`) verified against an active license and issued municipal permit.
- **`INCONCLUSIVE`:** Brightside Handyman LLC (`TX0200`, `TX0209`, `TX0218`) lacks an authoritative license ID; a name-only match in `licenses.json` is strictly rejected.

### 4. Optional Local-LLM / BYO-LLM Board Briefing

```bash
civic-ledger explain audit-output/audit_findings.json \
  --out audit-output/board_prompt.txt

# Optional: pipe directly into a local Ollama model (zero cloud upload)
ollama run llama3.2 < audit-output/board_prompt.txt
```

`civic-ledger explain` enforces a strict field-and-type schema gate (`tests/test_privacy.py`): it refuses raw CSVs and rejects any JSON with unexpected keys or invalid value types. See [`docs/PRIVACY.md`](docs/PRIVACY.md).

---

## Deterministic Audit Rules (v0.3)

Full specifications and false-positive guards are documented in [`rules/RULES.md`](rules/RULES.md):

1. **`DUP_INVOICE`** (`P1`) — Duplicate positive expenses matching normalized vendor, nonempty invoice ID, and exact amount within 90 days.
2. **`SPLIT_THRESHOLD`** (`P2`) — Multiple unapproved sub-threshold expenses within 7 days summing to >= board threshold (grouped by `project_id`, with configurable `(vendor, category)` fallback when `project_id` is blank).
3. **`RESERVE_DRIFT`** (`P2`) — Positive disbursements from the configured restricted/reserve fund (`reserve` for HOAs, `restricted_grant` for nonprofits) outside allowed categories.
4. **`FEE_SPIKE`** (`P2`) — Monthly management or fiscal-sponsor fee exceeding 125% of the prior 3-month median (exact integer comparison) AND increasing by >= $100.
5. **`MISSING_APPROVAL`** (`P2`) — Single non-exempt disbursement >= board approval threshold missing an `approval_id`.
6. **`ROUND_NUMBER_REPEAT`** (`P3`) — Three or more unapproved round-dollar disbursements to the same vendor within 30 days, excluding contracted recurring categories.
7. **`SELF_APPROVAL`** (`P1`, optional columns) — Positive disbursement where optional `entered_by` matches `approved_by` (separation-of-duties control event; 100% backward compatible when columns are omitted).
8. **`PRE_PAYOUT_BANK_CHANGE`** (`P1`, optional column) — Positive disbursement occurring within the configured threshold window (default: 14 days via `[bank_change].window_days`) after optional `bank_account_changed_date`.
9. **Opt-in offline public-record checks (`--vendors` + `--snapshots`):** `EXCLUSION_MATCH_REVIEW` (`P0`), `LICENSE_STATUS_CONFLICT` (`P1`), and `PERMIT_NOT_CORROBORATED` (`P2`), using strict authoritative ID + jurisdiction matching only.

---

## Testing & Roadmap

```bash
pip install -e ".[dev]"
pytest
```

See [`docs/BACKTEST.md`](docs/BACKTEST.md) for the 7-scenario offline HOA typology backtest suite, and [`docs/ROADMAP.md`](docs/ROADMAP.md) for Q1–Q4 milestones and explicit non-goals.

## Licensing

- **Code and tests** (`civic_ledger/`, `tests/`): [Apache License 2.0](LICENSE)
- **Policies, documentation, and synthetic examples** (`rules/`, `docs/`, `examples/`, `README.md`, `CONTRIBUTING.md`): [CC BY 4.0](LICENSE-DOCS)
