# Anonymized HOA Fraud Typology Backtest Suite

*Licensed under CC BY 4.0 (see `LICENSE-DOCS`).*

Civic Ledger includes a deterministic, offline backtest suite and evaluation harness under [`examples/backtest/`](../examples/backtest/) and [`tests/test_backtest_typologies.py`](../tests/test_backtest_typologies.py). It verifies that Civic Ledger v0.3's accounting rules, internal-control checks, and offline public-record corroboration catch realistic small-organization / HOA financial-abuse patterns with high precision and zero false-positive noise on clean and ambiguous controls.

## Privacy & Synthetic-Data Boundary

Every fixture in this suite is **100% synthetic and anonymized** at the institutional/business-entity level, strictly adhering to [`docs/PRIVACY.md`](PRIVACY.md):

- Zero real HOAs, zero real individuals, zero real vendor names, and zero personal PII.
- Zero third-party runtime dependencies and zero network calls (`socket.socket` is blocked for every test).
- Optional internal-control identifiers (`entered_by`, `approved_by`) are verified to be redacted from JSON, Markdown, and HTML outputs.

## Scenarios

| # | Scenario Directory | Typology / Control Tested | Expected Rules & Priorities | Expected Evidence Status |
|---|---|---|---|---|
| 1 | [`01_threshold_splitting`](../examples/backtest/01_threshold_splitting/) | Sub-threshold payments split within the 7-day window below the $2,500 board limit | `SPLIT_THRESHOLD` (`P2`) | `NOT_CHECKED` |
| 2 | [`02_expired_license_unpermitted`](../examples/backtest/02_expired_license_unpermitted/) | Contractor billing above threshold with expired license on tx date + uncorroborated permit (with clean licensed contractor control) | `MISSING_APPROVAL` (`P2 → P1`), `LICENSE_STATUS_CONFLICT` (`P1`), `PERMIT_NOT_CORROBORATED` (`P2`) | `CONTRADICTION` (0 findings on clean vendor) |
| 3 | [`03_excluded_vendor`](../examples/backtest/03_excluded_vendor/) | Payment to a vendor matching an active public exclusion on tx date (with clean vendor control) | `MISSING_APPROVAL` (`P2 → P0`), `EXCLUSION_MATCH_REVIEW` (`P0`) | `CONTRADICTION` (0 findings on clean vendor) |
| 4 | [`04_self_approval_bank_change`](../examples/backtest/04_self_approval_bank_change/) | `entered_by == approved_by` (redacted in output) + payout 3 days after `bank_account_changed_date` | `SELF_APPROVAL` (`P1`), `PRE_PAYOUT_BANK_CHANGE` (`P1`) | `NOT_CHECKED` (0 identifier leaks) |
| 5 | [`05_round_retainer_duplicate_billing`](../examples/backtest/05_round_retainer_duplicate_billing/) | Four recurring round-dollar weekend retainers + duplicate invoice/amount billing | `DUP_INVOICE` (`P1`), `ROUND_NUMBER_REPEAT` (`P3`) | `NOT_CHECKED` |
| 6 | [`06_ambiguous_stale_negative_control`](../examples/backtest/06_ambiguous_stale_negative_control/) | **Precision control:** name-only vendor match + stale snapshot (`as_of_date < tx_date`) | `MISSING_APPROVAL` (`P2` only — **no** `P0`/`P1` escalation) | `INCONCLUSIVE` (0 false `CONTRADICTION`s) |
| 7 | [`07_clean_baseline_control`](../examples/backtest/07_clean_baseline_control/) | **Zero-false-positive control:** normal seasonal HOA operations with valid licenses/permits and dual approvals across all 11 rules | 0 findings (`P0`: 0, `P1`: 0, `P2`: 0, `P3`: 0) | 0 false `CONTRADICTION`s |

## Reproduce Offline (< 2 Seconds)

Run the full backtest suite (including determinism and `civic-ledger explain` schema-gate checks across all 7 scenarios):

```bash
uv run --extra dev pytest tests/test_backtest_typologies.py -v
```

Or run the CLI manually against any scenario, for example Scenario 2:

```bash
civic-ledger audit examples/backtest/02_expired_license_unpermitted/ledger.csv \
  --vendors examples/backtest/02_expired_license_unpermitted/vendors.csv \
  --snapshots examples/backtest/02_expired_license_unpermitted/snapshots/ \
  --out audit-output-backtest-02/
```
