# Civic Ledger

**Local-first financial self-auditing for the organizations we run together.**

Civic Ledger is a lightweight, zero-dependency Python CLI that helps volunteer treasurers and boards of small organizations—HOAs, housing co-ops, and small nonprofits—run transparent, reproducible internal financial reviews completely offline at **$0 cost**.

- **Zero AI math:** All six audit checks run in deterministic Python using exact integer-cent arithmetic (`Decimal`) and configurable TOML policies.
- **Evidence you can inspect:** Every finding cites exact CSV line numbers, transaction IDs, dollar calculations, and SHA-256 hashes of the input ledger and policy file.
- **Privacy by construction:** Default audits make zero network calls. The optional AI bridge (`civic-ledger explain`) accepts *only* validated findings JSON—never raw ledgers or bank statements—and outputs a prompt for a local model (Ollama) or your own workflow.
- **Findings are review prompts, never accusations:** Every item pairs exact evidence with a plain-English verification question for the board.

---

## Try It in 10 Seconds (Zero Install, Offline)

Requires Python 3.11+. No third-party packages, API keys, or internet access required.

```bash
git clone https://github.com/VentureStudioAssociates/civic-ledger.git
cd civic-ledger
python3 -m civic_ledger demo
```

Or inspect the pre-generated report directly on GitHub without running anything:
- **[Sample Board Audit Report](examples/oakridge-hoa/sample_audit_report.md)** (generated from the 288-row synthetic Oakridge HOA ledger)
- **[Planted Anomalies & Clean Near-Misses](examples/oakridge-hoa/ANOMALIES.md)** and **[Ground Truth Manifest](examples/oakridge-hoa/expected_findings.json)**

### Sample Output (`python3 -m civic_ledger demo`)

```text
Civic Ledger v0.1.0 | Policy: oakridge-hoa-default | Rows: 288 | Rules: 6 | Findings: 8 | Skipped: 0
  - [DUP_INVOICE] DUP_INVOICE-TX0064-TX0072 (CSV line 65, 73)
  - [DUP_INVOICE] DUP_INVOICE-TX0152-TX0168 (CSV line 153, 169)
  - [SPLIT_THRESHOLD] SPLIT_THRESHOLD-TX0110-TX0114 (CSV line 111, 115)
  - [RESERVE_DRIFT] RESERVE_DRIFT-TX0185 (CSV line 186)
  - [FEE_SPIKE] FEE_SPIKE-TX0221 (CSV line 222)
  - [MISSING_APPROVAL] MISSING_APPROVAL-TX0092 (CSV line 93)
  - [MISSING_APPROVAL] MISSING_APPROVAL-TX0256 (CSV line 257)
  - [ROUND_NUMBER_REPEAT] ROUND_NUMBER_REPEAT-TX0200-TX0209-TX0218 (CSV line 201, 210, 219)
Wrote: audit-output/audit_findings.json
Wrote: audit-output/audit_report.md
```

*Benchmark honesty:* The automated test suite verifies **100% detection (8/8 planted groups) and 0 false positives** across the 288-row published synthetic fixture (including 12 deliberate clean near-misses). Real-world accuracy on live organization ledgers is unevaluated and scheduled for Q2 local pilots.

---

## Why Deterministic Code + Optional Local LLM Beats Black-Box Cloud AI

Most small organizations cannot afford $10,000+ annual CPA audits, yet handing raw financial ledgers to cloud AI tools creates unacceptable privacy risk and unreliable arithmetic.

| Approach | Reproducibility | Raw Data Privacy | Cost |
|---|---|---|---|
| Upload ledger to cloud AI | Low (non-deterministic math) | Raw PII/vendor data leaves device | Per-token / SaaS fee |
| **Civic Ledger (Code detects, optional local LLM explains)** | **Byte-identical JSON & Markdown** | **100% local; AI sees only validated findings JSON** | **$0 offline** |

---

## CLI Usage

Install the `civic-ledger` command locally (optional):

```bash
pip install -e .
```

### 1. Normalize a QuickBooks Online or AppFolio HOA CSV Export

```bash
civic-ledger normalize examples/adapters/quickbooks_sample.csv \
  --profile quickbooks \
  --out audit-output/qb_canonical.csv

civic-ledger normalize examples/adapters/appfolio_sample.csv \
  --profile appfolio \
  --out audit-output/af_canonical.csv
```

### 2. Validate & Audit a Ledger

```bash
civic-ledger validate examples/oakridge-hoa/ledger.csv
civic-ledger audit examples/oakridge-hoa/ledger.csv \
  --config rules/default.toml \
  --out audit-output/
```

Boards can edit thresholds, windows, and allowed reserve categories directly in [`rules/default.toml`](rules/default.toml) without modifying Python code.

### 3. Optional Local-LLM / BYO-LLM Board Briefing

```bash
civic-ledger explain audit-output/audit_findings.json \
  --out audit-output/board_prompt.txt

# Optional: pipe directly into a local Ollama model (zero cloud upload)
ollama run llama3.2 < audit-output/board_prompt.txt
```

`civic-ledger explain` enforces a strict schema gate (`tests/test_privacy.py`): it refuses raw CSVs and rejects any JSON containing unexpected fields. See [`docs/PRIVACY.md`](docs/PRIVACY.md).

---

## Six Deterministic Audit Rules (v0.1)

Full specifications and false-positive guards are documented in [`rules/RULES.md`](rules/RULES.md):

1. **`DUP_INVOICE`** — Duplicate positive expenses matching normalized vendor, nonempty invoice ID, and exact amount within 90 days.
2. **`SPLIT_THRESHOLD`** — Multiple unapproved sub-threshold expenses within 7 days summing to >= $2,500 (grouped by `project_id`, with configurable `(vendor, category)` fallback when `project_id` is blank).
3. **`RESERVE_DRIFT`** — Positive `reserve` fund disbursements outside allowed capital/reserve categories (`capital_repair`, `capital_replacement`, `reserve_study`).
4. **`FEE_SPIKE`** — Monthly management fee exceeding 125% of the prior 3-month median AND increasing by >= $100.
5. **`MISSING_APPROVAL`** — Single non-exempt disbursement >= $2,500 missing an `approval_id`.
6. **`ROUND_NUMBER_REPEAT`** — Three or more unapproved round-dollar disbursements (>= $500, divisible by $100) to the same vendor within 30 days, excluding contracted recurring categories.

---

## Roadmap

See [`docs/ROADMAP.md`](docs/ROADMAP.md) for full details:

- **v0.1 (Now):** Offline zero-dependency CLI, 6 deterministic rules, QuickBooks/AppFolio normalizers, 288-row synthetic HOA fixture, findings-only prompt bridge, `pytest` suite.
- **Q1:** Community-reviewed co-op & nonprofit policy packs, declarative CSV column mappings, accessibility polish.
- **Q2:** Consent-based local pilots with volunteer treasurers, empirical precision/recall calibration, reserve budget reconciliation.
- **Q3:** Local human disposition log and optional local-LLM adapter with automated citation verification.
- **Q4:** Stable `1.0` findings schema, community policy governance, independent evaluation.

---

## Testing

```bash
pip install -e ".[dev]"
pytest
```

## Licensing

- **Code and tests** (`civic_ledger/`, `tests/`): [Apache License 2.0](LICENSE)
- **Policies, documentation, and synthetic examples** (`rules/`, `docs/`, `examples/`, `README.md`, `CONTRIBUTING.md`): [CC BY 4.0](LICENSE-DOCS)
