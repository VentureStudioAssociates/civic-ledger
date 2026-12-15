# Civic Ledger Audit Rules (v0.1)

*Licensed under CC BY 4.0 (see `LICENSE-DOCS`).*

All six rules in Civic Ledger are **100% deterministic**, use exact integer-cent arithmetic (`Decimal` -> cents), and emit structured findings with CSV line numbers and exact calculations. Thresholds and category lists are configured in `rules/default.toml`.

| Rule ID | What It Checks | Key False-Positive Guards |
|---|---|---|
| `DUP_INVOICE` | 2+ positive expenses sharing normalized `vendor`, nonempty `invoice_id`, and exact `amount` within `duplicate.window_days` (default: 90 days). | Ignores receipts (negative amounts) and blank `invoice_id`. Normalizes Unicode, case, and whitespace while preserving raw evidence. Emits one finding per cluster without double-counting. |
| `SPLIT_THRESHOLD` | 2+ unapproved positive expenses below `approval.threshold_cents` ($2,500) within `split.window_days` (default: 7 days) whose sum is >= threshold. | Requires distinct nonempty `invoice_id`s and blank `approval_id`; excludes `DUP_INVOICE` participants and exempt categories. Groups primarily by `(vendor, project_id)`; when `split.fallback_to_category = true` and `project_id` is blank, falls back to `(vendor, category)` excluding utilities, insurance, management fees, and internal transfers. |
| `RESERVE_DRIFT` | Positive disbursement from `fund = "reserve"` whose `category` is outside `reserve.allowed_categories` (`capital_repair`, `capital_replacement`, `reserve_study`). | Excludes `internal_transfer` and receipts. Does not attempt reserve-adequacy actuarial modeling (deferred to Q2). |
| `FEE_SPIKE` | Positive `management_fee` exceeding `100 + fee_spike.increase_percent`% (default: 125%) of the prior 3 complete calendar months' median for the same vendor AND increasing by at least `minimum_increase_cents` ($100). | Requires exactly 1 positive management fee in the current month and each of the 3 baseline months. Incomplete warmup histories are skipped; ambiguous multi-fee months are recorded in `skipped_checks`. |
| `MISSING_APPROVAL` | Single positive expense >= `approval.threshold_cents` ($2,500) with a blank `approval_id`. | Excludes `approval.exempt_categories` (`internal_transfer`) and receipts. |
| `ROUND_NUMBER_REPEAT` | >= 3 unapproved positive expenses of an identical amount >= $500, divisible by $100, to the same vendor within 30 days. | Requires distinct nonempty `invoice_id`s; excludes contracted recurring categories (`management_fee`, `insurance`, `utilities`, `internal_transfer`), approved items, and `DUP_INVOICE` / `SPLIT_THRESHOLD` participants. |

## Why `ROUND_NUMBER_REPEAT` Instead of `WEEKEND_POSTING`?

Volunteer HOA and small-nonprofit treasurers routinely enter bookkeeping batches on Saturday mornings or Sunday evenings. Flagging weekend dates generates high noise for volunteer-run organizations, whereas repeated unapproved round-dollar disbursements to a single vendor are a classic, lower-noise internal-control review prompt.
