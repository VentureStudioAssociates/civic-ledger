# Oakridge HOA Synthetic Fixture — Planted Anomalies & Near-Misses

*Licensed under CC BY 4.0 (see `LICENSE-DOCS`). All names, invoices, and figures in `ledger.csv` are 100% fictitious.*

`examples/oakridge-hoa/ledger.csv` simulates 12 months (January–December 2025, 288 rows) of a 60-unit homeowners association's operating and reserve ledgers.

## Planted Anomalies (8 Expected Groups)

Machine-readable ground truth is published independently in `expected_findings.json`.

| # | Rule | Planted Scenario |
|---|---|---|
| 1 | `DUP_INVOICE` | `Greenleaf Grounds` invoice `GL-2025-0318` ($1,450.00) paid twice 12 days apart (Mar 18 & Mar 30) with casing/whitespace variation (`greenleaf  grounds`). |
| 2 | `DUP_INVOICE` | `Clearview Pool Service` invoice `CP-8841` ($925.00) paid twice 19 days apart (Jul 05 by check, Jul 24 by ACH). |
| 3 | `SPLIT_THRESHOLD` | `Ridgeway Electrical` (`PRJ-GATE-2025`) split across two unapproved invoices 4 days apart (May 11 & May 15): $1,420.00 + $1,380.00 = $2,800.00 (exceeding $2,500.00 threshold). |
| 4 | `RESERVE_DRIFT` | `Greenleaf Grounds` ($1,950.00 on Aug 14) routine operating `landscaping` paid from the `reserve` fund. |
| 5 | `FEE_SPIKE` | `Harborview Property Mgmt` October management fee rose to $2,450.00 (+36.1% / +$650.00 over the prior 3-month median of $1,800.00). |
| 6 | `MISSING_APPROVAL` | `Apex Roofing & Gutters` ($3,200.00 on Apr 19) operating maintenance disbursement with blank `approval_id`. |
| 7 | `MISSING_APPROVAL` | `Northstar Legal LLP` ($2,850.00 on Nov 12) legal invoice above $2,500.00 with blank `approval_id`. |
| 8 | `ROUND_NUMBER_REPEAT` | `Brightside Handyman LLC` three unapproved $600.00 round-dollar payments within 21 days (Sep 04, Sep 14, Sep 25) across distinct invoices (`BH-101`..`BH-103`). |

## Clean Near-Misses (Must Produce Zero False Positives)

The fixture intentionally includes realistic transactions near rule boundaries that must **not** be flagged:

- **Scheduled reserve transfers (`internal_transfer`):** Monthly $3,000.00 transfers out of `operating` and into `reserve` — exempt from `MISSING_APPROVAL` and `RESERVE_DRIFT`.
- **Approved large capital repairs & insurance:** Quarterly $3,400.00 insurance (`BD-2025-01`..`04`), $6,800.00 reserve roof repair (`BD-2025-05`), $2,900.00 reserve study (`BD-2025-06`), and $4,850.00 reserve pool heater replacement (`BD-2025-08`).
- **Approved multi-invoice project:** Two `Metro Paving Co` reserve invoices ($1,500 + $1,400) 3 days apart carrying `BD-2025-07`.
- **Sub-threshold single expense:** `Summit Security Corp` at $2,499.99 (one cent below the $2,500.00 threshold).
- **Outside split window:** Two unapproved `Cascade Irrigation` invoices ($1,350 + $1,300) 10 days apart (outside the 7-day window).
- **Outside duplicate window:** Two `Meadowbrook Signage` invoices sharing template ref `MS-100` ($410.00) 95 days apart (outside the 90-day window).
- **Contracted round-dollar utility & sub-minimum repeats:** Monthly $600.00 `Summit Disposal` (`utilities`, excluded contracted category) and two $500.00 `Cedar Tree Care` invoices within 15 days (count 2 < minimum 3).
