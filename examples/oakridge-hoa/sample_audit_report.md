# Civic Ledger Self-Audit Report

> **How to read this report:** Every item below is a deterministic prompt for human review generated entirely offline with zero AI math. A finding is a question for the board or treasurer to verify against source invoices and minutes — never a conclusion of wrongdoing.

## Audit Provenance

| Field | Value |
|---|---|
| Engine | `civic-ledger` v0.3.0 (schema 0.3) |
| Policy | `oakridge-hoa-default` (v0.1) |
| Rows Checked | 288 |
| Findings Flagged | 8 (`P0`: 0, `P1`: 2, `P2`: 5, `P3`: 1) |
| Evidence Statuses | `NOT_CHECKED`: 8 |
| Skipped Checks | 0 |
| Ledger SHA-256 | `8e853df1d71865bb121c53f8e38e55e67e7d4ceda241717c018182634e638c1d` |
| Policy SHA-256 | `8fabf9aaacd052712294809c58b72e9e02e87552dffa3903a6e1a3828bdc4656` |

## Summary by Rule

| Rule | Findings | Status |
|---|---:|---|
| `DUP_INVOICE` | 2 | Needs review |
| `SPLIT_THRESHOLD` | 1 | Needs review |
| `RESERVE_DRIFT` | 1 | Needs review |
| `FEE_SPIKE` | 1 | Needs review |
| `MISSING_APPROVAL` | 2 | Needs review |
| `ROUND_NUMBER_REPEAT` | 1 | Needs review |
| `SELF_APPROVAL` | 0 | No findings |
| `PRE_PAYOUT_BANK_CHANGE` | 0 | No findings |

## Findings for Board Review

### 1. [P1 | NOT_CHECKED] `DUP_INVOICE-TX0064-TX0072` (`DUP_INVOICE`)

**Review Priority:** `P1` | **Evidence Status:** `NOT_CHECKED`

**Rationale:** 2 positive expenses for Greenleaf Grounds share invoice 'GL-2025-0318' and exact amount $1,450.00 within 12 days (policy window: 90 days).

**Review question:** Was this invoice paid more than once, or was a vendor credit/refund issued?

| CSV Line | Role | Tx ID | Date | Vendor | Invoice | Amount | Fund | Category | Description |
|---:|---|---|---|---|---|---:|---|---|---|
| 65 | flagged | `TX0064` | 2025-03-18 | Greenleaf Grounds | GL-2025-0318 | $1,450.00 | operating | `landscaping` | Spring drainage clearing and grading |
| 73 | flagged | `TX0072` | 2025-03-30 | greenleaf  grounds | gl-2025-0318 | $1,450.00 | operating | `landscaping` | Spring drainage clearing and grading (re-submitted) |

### 2. [P1 | NOT_CHECKED] `DUP_INVOICE-TX0152-TX0168` (`DUP_INVOICE`)

**Review Priority:** `P1` | **Evidence Status:** `NOT_CHECKED`

**Rationale:** 2 positive expenses for Clearview Pool Service share invoice 'CP-8841' and exact amount $925.00 within 19 days (policy window: 90 days).

**Review question:** Was this invoice paid more than once, or was a vendor credit/refund issued?

| CSV Line | Role | Tx ID | Date | Vendor | Invoice | Amount | Fund | Category | Description |
|---:|---|---|---|---|---|---:|---|---|---|
| 153 | flagged | `TX0152` | 2025-07-05 | Clearview Pool Service | CP-8841 | $925.00 | operating | `general_maintenance` | Pool pump motor replacement |
| 169 | flagged | `TX0168` | 2025-07-24 | Clearview Pool Service | CP-8841 | $925.00 | operating | `general_maintenance` | Pool pump motor replacement |

### 3. [P2 | NOT_CHECKED] `SPLIT_THRESHOLD-TX0110-TX0114` (`SPLIT_THRESHOLD`)

**Review Priority:** `P2` | **Evidence Status:** `NOT_CHECKED`

**Rationale:** 2 unapproved sub-threshold expenses for Ridgeway Electrical (project 'PRJ-GATE-2025') within 4 days total $2,800.00, meeting or exceeding the $2,500.00 board approval threshold.

**Review question:** Were these related invoices for a single job split below the approval threshold, or were they independently authorized?

| CSV Line | Role | Tx ID | Date | Vendor | Invoice | Amount | Fund | Category | Description |
|---:|---|---|---|---|---|---:|---|---|---|
| 111 | flagged | `TX0110` | 2025-05-11 | Ridgeway Electrical | RE-4401 | $1,420.00 | operating | `general_maintenance` | Entry gate wiring upgrade - invoice 1 of 2 |
| 115 | flagged | `TX0114` | 2025-05-15 | Ridgeway Electrical | RE-4402 | $1,380.00 | operating | `general_maintenance` | Entry gate wiring upgrade - invoice 2 of 2 |

### 4. [P2 | NOT_CHECKED] `RESERVE_DRIFT-TX0185` (`RESERVE_DRIFT`)

**Review Priority:** `P2` | **Evidence Status:** `NOT_CHECKED`

**Rationale:** Reserve fund disbursement of $1,950.00 to Greenleaf Grounds is categorized as 'landscaping', outside configured reserve categories (capital_repair, capital_replacement, reserve_study).

**Review question:** Was this reserve-fund payment authorized for 'landscaping', or was it misclassified from the operating fund?

| CSV Line | Role | Tx ID | Date | Vendor | Invoice | Amount | Fund | Category | Description |
|---:|---|---|---|---|---|---:|---|---|---|
| 186 | flagged | `TX0185` | 2025-08-14 | Greenleaf Grounds | GL-RES-0814 | $1,950.00 | reserve | `landscaping` | Routine summer turf fertilizing paid from reserve account |

### 5. [P2 | NOT_CHECKED] `FEE_SPIKE-TX0221` (`FEE_SPIKE`)

**Review Priority:** `P2` | **Evidence Status:** `NOT_CHECKED`

**Rationale:** Monthly management_fee to Harborview Property Mgmt rose to $2,450.00, up $650.00 (36.1%) over the prior 3-month median of $1,800.00 (policy threshold: >25% and >= $100.00).

**Review question:** Does the management contract or a board resolution authorize this fee increase?

| CSV Line | Role | Tx ID | Date | Vendor | Invoice | Amount | Fund | Category | Description |
|---:|---|---|---|---|---|---:|---|---|---|
| 148 | baseline | `TX0147` | 2025-07-01 | Harborview Property Mgmt | HPM-2025-07 | $1,800.00 | operating | `management_fee` | 2025-07 contracted monthly property management fee |
| 172 | baseline | `TX0171` | 2025-08-01 | Harborview Property Mgmt | HPM-2025-08 | $1,800.00 | operating | `management_fee` | 2025-08 contracted monthly property management fee |
| 197 | baseline | `TX0196` | 2025-09-01 | Harborview Property Mgmt | HPM-2025-09 | $1,800.00 | operating | `management_fee` | 2025-09 contracted monthly property management fee |
| 222 | flagged | `TX0221` | 2025-10-01 | Harborview Property Mgmt | HPM-2025-10 | $2,450.00 | operating | `management_fee` | 2025-10 property management fee + unitemized admin surcharge |

### 6. [P2 | NOT_CHECKED] `MISSING_APPROVAL-TX0092` (`MISSING_APPROVAL`)

**Review Priority:** `P2` | **Evidence Status:** `NOT_CHECKED`

**Rationale:** Expense of $3,200.00 to Apex Roofing & Gutters meets or exceeds the $2,500.00 board approval threshold with no approval_id recorded.

**Review question:** Can the board locate meeting minutes or written authorization for this payment?

| CSV Line | Role | Tx ID | Date | Vendor | Invoice | Amount | Fund | Category | Description |
|---:|---|---|---|---|---|---:|---|---|---|
| 93 | flagged | `TX0092` | 2025-04-19 | Apex Roofing & Gutters | ARG-2025-144 | $3,200.00 | operating | `general_maintenance` | Emergency gutter and fascia repair - building C |

### 7. [P2 | NOT_CHECKED] `MISSING_APPROVAL-TX0256` (`MISSING_APPROVAL`)

**Review Priority:** `P2` | **Evidence Status:** `NOT_CHECKED`

**Rationale:** Expense of $2,850.00 to Northstar Legal LLP meets or exceeds the $2,500.00 board approval threshold with no approval_id recorded.

**Review question:** Can the board locate meeting minutes or written authorization for this payment?

| CSV Line | Role | Tx ID | Date | Vendor | Invoice | Amount | Fund | Category | Description |
|---:|---|---|---|---|---|---:|---|---|---|
| 257 | flagged | `TX0256` | 2025-11-12 | Northstar Legal LLP | NSL-2025-88 | $2,850.00 | operating | `legal_accounting` | Covenant amendment drafting and outside counsel |

### 8. [P3 | NOT_CHECKED] `ROUND_NUMBER_REPEAT-TX0200-TX0209-TX0218` (`ROUND_NUMBER_REPEAT`)

**Review Priority:** `P3` | **Evidence Status:** `NOT_CHECKED`

**Rationale:** 3 unapproved expenses of exact round amount $600.00 to Brightside Handyman LLC occurred within 21 days (policy threshold: >= 3 payments within 30 days).

**Review question:** Are itemized invoices or work orders on file supporting these repeated round-dollar disbursements?

| CSV Line | Role | Tx ID | Date | Vendor | Invoice | Amount | Fund | Category | Description |
|---:|---|---|---|---|---|---:|---|---|---|
| 201 | flagged | `TX0200` | 2025-09-04 | Brightside Handyman LLC | BH-101 | $600.00 | operating | `general_maintenance` | Misc clubhouse handyman work |
| 210 | flagged | `TX0209` | 2025-09-14 | Brightside Handyman LLC | BH-102 | $600.00 | operating | `general_maintenance` | Misc common area repair |
| 219 | flagged | `TX0218` | 2025-09-25 | Brightside Handyman LLC | BH-103 | $600.00 | operating | `general_maintenance` | Misc gate and fence maintenance |

## What Was Checked & Skipped

- **Rules evaluated:** `DUP_INVOICE`, `SPLIT_THRESHOLD`, `RESERVE_DRIFT`, `FEE_SPIKE`, `MISSING_APPROVAL`, `ROUND_NUMBER_REPEAT`, `SELF_APPROVAL`, `PRE_PAYOUT_BANK_CHANGE`
- **Skipped checks:** None.
- **Human verification checklist:** Confirm original vendor invoices, check images or bank statements, and board meeting minutes before taking action on any flagged row.
