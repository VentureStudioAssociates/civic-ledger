# Riverbend Community Pantry (501(c)(3)) — Planted Anomalies & Near-Misses

*Licensed under CC BY 4.0 (see `LICENSE-DOCS`). All names, invoices, and figures in `ledger.csv` are 100% fictitious.*

`examples/riverbend-nonprofit/ledger.csv` simulates 6 months (January–June 2025, 60 rows) of a small volunteer-run 501(c)(3) community food pantry using [`rules/nonprofit.toml`](../../rules/nonprofit.toml) (`$1,000.00` board approval threshold, `restricted_grant` fund, and `fiscal_sponsor_fee` monitoring) with **zero changes to the Python engine**.

## Planted Anomalies (5 Expected Groups)

Machine-readable ground truth is published independently in `expected_findings.json`.

| # | Rule | Planted Scenario |
|---|---|---|
| 1 | `DUP_INVOICE` | `Valley Harvest Foods` invoice `VHF-2025-44` ($780.00) paid twice 11 days apart (Feb 14 by check, Feb 25 by ACH) with vendor casing/spacing drift. |
| 2 | `SPLIT_THRESHOLD` | `ColdChain Commercial` (`PRJ-FREEZER`) split across two unapproved invoices 3 days apart ($620.00 + $580.00 = $1,200.00 >= $1,000.00 threshold). |
| 3 | `RESERVE_DRIFT` | `Riverbend Office Supply` ($640.00 on May 19) `administrative` expense charged to `restricted_grant` fund (allowed: `food_purchase`, `distribution`). |
| 4 | `FEE_SPIKE` | `Civic Fiscal Partners` April `fiscal_sponsor_fee` rose to $625.00 (+56.25% / +$225.00 over prior 3-month median of $400.00). |
| 5 | `MISSING_APPROVAL` | `Midwest Shelving Co` ($1,450.00 on Jun 04) unapproved operating purchase above $1,000.00 board threshold. |

## Clean Near-Misses (Must Produce Zero False Positives)

- Board-approved `restricted_grant` disbursements for `food_purchase` ($1,850/mo, $2,200 winter emergency) and `distribution` ($1,350 van lease).
- Board-approved split-looking `ColdChain Commercial` invoices ($550 + $550 on `PRJ-COOLER` with `BD-2025-09`).
- Scheduled `internal_transfer` ($1,500.00, exempt from approval).
- Single unapproved operating purchase of $999.99 (one cent below the $1,000.00 threshold).
