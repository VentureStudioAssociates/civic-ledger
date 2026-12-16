# Civic Ledger Self-Audit Report

> **How to read this report:** Every item below is a deterministic prompt for human review generated entirely offline with zero AI math. A finding is a question for the board or treasurer to verify against source invoices and minutes — never a conclusion of wrongdoing.

## Audit Provenance

| Field | Value |
|---|---|
| Engine | `civic-ledger` v0.3.0 (schema 0.3) |
| Policy | `riverbend-nonprofit-default` (v0.2) |
| Rows Checked | 60 |
| Findings Flagged | 5 (`P0`: 0, `P1`: 1, `P2`: 4, `P3`: 0) |
| Evidence Statuses | `NOT_CHECKED`: 5 |
| Skipped Checks | 0 |
| Ledger SHA-256 | `e05905661479be609655a23cd02b16dad694eedaddb0665f6ad51deb6b68ac89` |
| Policy SHA-256 | `6334af82524ee9fc06c58adb743baec68dd8ced8d4450efa0714137fdbb56247` |

## Summary by Rule

| Rule | Findings | Status |
|---|---:|---|
| `DUP_INVOICE` | 1 | Needs review |
| `SPLIT_THRESHOLD` | 1 | Needs review |
| `RESERVE_DRIFT` | 1 | Needs review |
| `FEE_SPIKE` | 1 | Needs review |
| `MISSING_APPROVAL` | 1 | Needs review |
| `ROUND_NUMBER_REPEAT` | 0 | No findings |
| `SELF_APPROVAL` | 0 | No findings |
| `PRE_PAYOUT_BANK_CHANGE` | 0 | No findings |

## Findings for Board Review

### 1. [P1 | NOT_CHECKED] `DUP_INVOICE-NP0015-NP0019` (`DUP_INVOICE`)

**Review Priority:** `P1` | **Evidence Status:** `NOT_CHECKED`

**Rationale:** 2 positive expenses for Valley Harvest Foods share invoice 'VHF-2025-44' and exact amount $780.00 within 11 days (policy window: 90 days).

**Review question:** Was this invoice paid more than once, or was a vendor credit/refund issued?

| CSV Line | Role | Tx ID | Date | Vendor | Invoice | Amount | Fund | Category | Description |
|---:|---|---|---|---|---|---:|---|---|---|
| 16 | flagged | `NP0015` | 2025-02-14 | Valley Harvest Foods | VHF-2025-44 | $780.00 | restricted_grant | `food_purchase` | Dry goods pallet order |
| 20 | flagged | `NP0019` | 2025-02-25 | valley harvest  foods | vhf-2025-44 | $780.00 | restricted_grant | `food_purchase` | Dry goods pallet order (duplicate settlement) |

### 2. [P2 | NOT_CHECKED] `SPLIT_THRESHOLD-NP0025-NP0027` (`SPLIT_THRESHOLD`)

**Review Priority:** `P2` | **Evidence Status:** `NOT_CHECKED`

**Rationale:** 2 unapproved sub-threshold expenses for ColdChain Commercial (project 'PRJ-FREEZER') within 3 days total $1,200.00, meeting or exceeding the $1,000.00 board approval threshold.

**Review question:** Were these related invoices for a single job split below the approval threshold, or were they independently authorized?

| CSV Line | Role | Tx ID | Date | Vendor | Invoice | Amount | Fund | Category | Description |
|---:|---|---|---|---|---|---:|---|---|---|
| 26 | flagged | `NP0025` | 2025-03-11 | ColdChain Commercial | CC-311 | $620.00 | operating | `general_operations` | Chest freezer purchase invoice 1 of 2 |
| 28 | flagged | `NP0027` | 2025-03-14 | ColdChain Commercial | CC-314 | $580.00 | operating | `general_operations` | Chest freezer purchase invoice 2 of 2 |

### 3. [P2 | NOT_CHECKED] `RESERVE_DRIFT-NP0049` (`RESERVE_DRIFT`)

**Review Priority:** `P2` | **Evidence Status:** `NOT_CHECKED`

**Rationale:** Restricted grant fund disbursement of $640.00 to Riverbend Office Supply is categorized as 'administrative', outside configured restricted grant categories (distribution, food_purchase).

**Review question:** Was this restricted grant-fund payment authorized for 'administrative', or was it misclassified from the operating fund?

| CSV Line | Role | Tx ID | Date | Vendor | Invoice | Amount | Fund | Category | Description |
|---:|---|---|---|---|---|---:|---|---|---|
| 50 | flagged | `NP0049` | 2025-05-19 | Riverbend Office Supply | ROS-GRANT-01 | $640.00 | restricted_grant | `administrative` | Back-office printer supplies charged to restricted food grant |

### 4. [P2 | NOT_CHECKED] `FEE_SPIKE-NP0033` (`FEE_SPIKE`)

**Review Priority:** `P2` | **Evidence Status:** `NOT_CHECKED`

**Rationale:** Monthly fiscal_sponsor_fee to Civic Fiscal Partners rose to $625.00, up $225.00 (56.2%) over the prior 3-month median of $400.00 (policy threshold: >25% and >= $100.00).

**Review question:** Does the management contract or a board resolution authorize this fee increase?

| CSV Line | Role | Tx ID | Date | Vendor | Invoice | Amount | Fund | Category | Description |
|---:|---|---|---|---|---|---:|---|---|---|
| 4 | baseline | `NP0003` | 2025-01-03 | Civic Fiscal Partners | CFP-01 | $400.00 | operating | `fiscal_sponsor_fee` | 2025-01 contracted monthly fiscal sponsor fee |
| 12 | baseline | `NP0011` | 2025-02-03 | Civic Fiscal Partners | CFP-02 | $400.00 | operating | `fiscal_sponsor_fee` | 2025-02 contracted monthly fiscal sponsor fee |
| 23 | baseline | `NP0022` | 2025-03-03 | Civic Fiscal Partners | CFP-03 | $400.00 | operating | `fiscal_sponsor_fee` | 2025-03 contracted monthly fiscal sponsor fee |
| 34 | flagged | `NP0033` | 2025-04-03 | Civic Fiscal Partners | CFP-04 | $625.00 | operating | `fiscal_sponsor_fee` | 2025-04 fiscal sponsor fee + unitemized surcharge |

### 5. [P2 | NOT_CHECKED] `MISSING_APPROVAL-NP0053` (`MISSING_APPROVAL`)

**Review Priority:** `P2` | **Evidence Status:** `NOT_CHECKED`

**Rationale:** Expense of $1,450.00 to Midwest Shelving Co meets or exceeds the $1,000.00 board approval threshold with no approval_id recorded.

**Review question:** Can the board locate meeting minutes or written authorization for this payment?

| CSV Line | Role | Tx ID | Date | Vendor | Invoice | Amount | Fund | Category | Description |
|---:|---|---|---|---|---|---:|---|---|---|
| 54 | flagged | `NP0053` | 2025-06-04 | Midwest Shelving Co | MSC-604 | $1,450.00 | operating | `general_operations` | Warehouse heavy-duty shelving installation |

## What Was Checked & Skipped

- **Rules evaluated:** `DUP_INVOICE`, `SPLIT_THRESHOLD`, `RESERVE_DRIFT`, `FEE_SPIKE`, `MISSING_APPROVAL`, `ROUND_NUMBER_REPEAT`, `SELF_APPROVAL`, `PRE_PAYOUT_BANK_CHANGE`
- **Skipped checks:** None.
- **Human verification checklist:** Confirm original vendor invoices, check images or bank statements, and board meeting minutes before taking action on any flagged row.
