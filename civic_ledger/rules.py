"""Deterministic financial audit rules with exact evidence citations."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta

from civic_ledger.config import AuditPolicy
from civic_ledger.ledger import LoadedLedger, Transaction, format_cents

INTERNAL_RULE_ORDER: tuple[str, ...] = (
    "DUP_INVOICE",
    "SPLIT_THRESHOLD",
    "RESERVE_DRIFT",
    "FEE_SPIKE",
    "MISSING_APPROVAL",
    "ROUND_NUMBER_REPEAT",
    "SELF_APPROVAL",
    "PRE_PAYOUT_BANK_CHANGE",
)

CORROBORATION_RULE_ORDER: tuple[str, ...] = (
    "EXCLUSION_MATCH_REVIEW",
    "LICENSE_STATUS_CONFLICT",
    "PERMIT_NOT_CORROBORATED",
)

RULE_ORDER: tuple[str, ...] = INTERNAL_RULE_ORDER + CORROBORATION_RULE_ORDER

PRIORITIES: tuple[str, ...] = ("P0", "P1", "P2", "P3")
PRIORITY_RANK: dict[str, int] = {p: idx for idx, p in enumerate(PRIORITIES)}

EVIDENCE_STATUSES: tuple[str, ...] = (
    "CORROBORATED",
    "CONTRADICTION",
    "INCONCLUSIVE",
    "NOT_APPLICABLE",
    "NOT_CHECKED",
)

BASE_RULE_PRIORITY: dict[str, str] = {
    "DUP_INVOICE": "P1",
    "SPLIT_THRESHOLD": "P2",
    "RESERVE_DRIFT": "P2",
    "FEE_SPIKE": "P2",
    "MISSING_APPROVAL": "P2",
    "ROUND_NUMBER_REPEAT": "P3",
    "SELF_APPROVAL": "P1",
    "PRE_PAYOUT_BANK_CHANGE": "P1",
    "EXCLUSION_MATCH_REVIEW": "P0",
    "LICENSE_STATUS_CONFLICT": "P1",
    "PERMIT_NOT_CORROBORATED": "P2",
}


def escalate_priority(priority: str, *, to_p0: bool = False) -> str:
    """Escalate a finding's review priority deterministically on corroboration contradiction."""
    if to_p0:
        return "P0"
    if priority == "P3":
        return "P2"
    if priority == "P2":
        return "P1"
    return priority


@dataclass(frozen=True)
class EvidenceItem:
    row: int
    transaction_id: str
    date: str
    vendor: str
    invoice_id: str
    amount_cents: int
    category: str
    fund: str
    description: str
    role: str  # "flagged" or "baseline"

    def to_dict(self) -> dict:
        return {
            "row": self.row,
            "transaction_id": self.transaction_id,
            "date": self.date,
            "vendor": self.vendor,
            "invoice_id": self.invoice_id,
            "amount_cents": self.amount_cents,
            "category": self.category,
            "fund": self.fund,
            "description": self.description,
            "role": self.role,
        }


@dataclass(frozen=True)
class Finding:
    finding_id: str
    rule_id: str
    severity: str
    rationale: str
    calculation: dict
    evidence: tuple[EvidenceItem, ...]
    review_question: str
    priority: str = "P2"
    evidence_status: str = "NOT_CHECKED"
    corroboration_notes: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return {
            "finding_id": self.finding_id,
            "rule_id": self.rule_id,
            "severity": self.severity,
            "priority": self.priority,
            "evidence_status": self.evidence_status,
            "corroboration_notes": list(self.corroboration_notes),
            "rationale": self.rationale,
            "calculation": self.calculation,
            "evidence": [item.to_dict() for item in self.evidence],
            "review_question": self.review_question,
        }


@dataclass(frozen=True)
class SkippedCheck:
    rule_id: str
    scope: str
    reason: str

    def to_dict(self) -> dict:
        return {
            "rule_id": self.rule_id,
            "scope": self.scope,
            "reason": self.reason,
        }


@dataclass(frozen=True)
class AuditResult:
    findings: tuple[Finding, ...]
    skipped_checks: tuple[SkippedCheck, ...]
    rules_evaluated: tuple[str, ...]


def _evidence_from_tx(tx: Transaction, role: str = "flagged") -> EvidenceItem:
    return EvidenceItem(
        row=tx.row_number,
        transaction_id=tx.transaction_id,
        date=tx.date_raw,
        vendor=tx.vendor,
        invoice_id=tx.invoice_id,
        amount_cents=tx.amount_cents,
        category=tx.category,
        fund=tx.fund,
        description=tx.description,
        role=role,
    )


def _group_finding_id(rule_id: str, txs: list[Transaction]) -> str:
    ids = "-".join(sorted(tx.transaction_id for tx in txs))
    return f"{rule_id}-{ids}"


def _check_dup_invoice(
    txs: tuple[Transaction, ...], policy: AuditPolicy
) -> tuple[list[Finding], set[str]]:
    buckets: dict[tuple[str, str, int], list[Transaction]] = defaultdict(list)
    for tx in txs:
        if tx.amount_cents > 0 and tx.invoice_id_norm:
            buckets[(tx.vendor_norm, tx.invoice_id_norm, tx.amount_cents)].append(tx)

    findings: list[Finding] = []
    participants: set[str] = set()
    window = timedelta(days=policy.duplicate_window_days)

    for key in sorted(buckets):
        group = sorted(buckets[key], key=lambda t: (t.date, t.transaction_id))
        i = 0
        while i < len(group):
            anchor = group[i]
            j = i + 1
            while j < len(group) and (group[j].date - anchor.date) <= window:
                j += 1
            cluster = group[i:j]
            if len(cluster) >= 2:
                span_days = (cluster[-1].date - cluster[0].date).days
                for tx in cluster:
                    participants.add(tx.transaction_id)
                findings.append(
                    Finding(
                        finding_id=_group_finding_id("DUP_INVOICE", cluster),
                        rule_id="DUP_INVOICE",
                        severity="review",
                        priority=BASE_RULE_PRIORITY["DUP_INVOICE"],
                        evidence_status="NOT_CHECKED",
                        rationale=(
                            f"{len(cluster)} positive expenses for {cluster[0].vendor} share "
                            f"invoice {cluster[0].invoice_id!r} and exact amount "
                            f"{format_cents(cluster[0].amount_cents)} within {span_days} days "
                            f"(policy window: {policy.duplicate_window_days} days)."
                        ),
                        calculation={
                            "count": len(cluster),
                            "amount_cents": cluster[0].amount_cents,
                            "span_days": span_days,
                            "window_days": policy.duplicate_window_days,
                        },
                        evidence=tuple(_evidence_from_tx(tx) for tx in cluster),
                        review_question=(
                            "Was this invoice paid more than once, or was a vendor credit/refund issued?"
                        ),
                    )
                )
                i = j
            else:
                i += 1

    return findings, participants


def _check_split_threshold(
    txs: tuple[Transaction, ...],
    policy: AuditPolicy,
    dup_participants: set[str],
) -> tuple[list[Finding], set[str]]:
    buckets: dict[tuple[str, str, str], list[Transaction]] = defaultdict(list)

    for tx in txs:
        if tx.transaction_id in dup_participants:
            continue
        if tx.amount_cents <= 0 or tx.amount_cents >= policy.approval_threshold_cents:
            continue
        if tx.approval_id:
            continue
        if not tx.invoice_id_norm:
            continue
        if tx.category in policy.approval_exempt_categories:
            continue

        if tx.project_id_norm:
            buckets[("project_id", tx.vendor_norm, tx.project_id_norm)].append(tx)
        elif (
            policy.split_fallback_to_category
            and tx.category not in policy.split_fallback_exclude_categories
        ):
            buckets[("vendor_category_fallback", tx.vendor_norm, tx.category)].append(tx)

    findings: list[Finding] = []
    participants: set[str] = set()
    window = timedelta(days=policy.split_window_days)

    for key in sorted(buckets):
        basis, _vendor_norm, group_label = key
        group = sorted(buckets[key], key=lambda t: (t.date, t.transaction_id))
        i = 0
        while i < len(group):
            anchor = group[i]
            j = i + 1
            while j < len(group) and (group[j].date - anchor.date) <= window:
                j += 1
            window_slice = group[i:j]

            # Require distinct normalized invoice IDs within the candidate cluster.
            seen_invoices: set[str] = set()
            distinct_cluster: list[Transaction] = []
            for tx in window_slice:
                if tx.invoice_id_norm not in seen_invoices:
                    seen_invoices.add(tx.invoice_id_norm)
                    distinct_cluster.append(tx)

            total_cents = sum(tx.amount_cents for tx in distinct_cluster)
            if len(distinct_cluster) >= 2 and total_cents >= policy.approval_threshold_cents:
                span_days = (distinct_cluster[-1].date - distinct_cluster[0].date).days
                for tx in distinct_cluster:
                    participants.add(tx.transaction_id)

                basis_desc = (
                    f"project {distinct_cluster[0].project_id!r}"
                    if basis == "project_id"
                    else f"category {group_label!r} (no project_id provided; fallback grouping)"
                )
                findings.append(
                    Finding(
                        finding_id=_group_finding_id("SPLIT_THRESHOLD", distinct_cluster),
                        rule_id="SPLIT_THRESHOLD",
                        severity="review",
                        priority=BASE_RULE_PRIORITY["SPLIT_THRESHOLD"],
                        evidence_status="NOT_CHECKED",
                        rationale=(
                            f"{len(distinct_cluster)} unapproved sub-threshold expenses for "
                            f"{distinct_cluster[0].vendor} ({basis_desc}) within {span_days} days "
                            f"total {format_cents(total_cents)}, meeting or exceeding the "
                            f"{format_cents(policy.approval_threshold_cents)} board approval threshold."
                        ),
                        calculation={
                            "count": len(distinct_cluster),
                            "total_cents": total_cents,
                            "threshold_cents": policy.approval_threshold_cents,
                            "span_days": span_days,
                            "window_days": policy.split_window_days,
                            "grouping_basis": basis,
                        },
                        evidence=tuple(_evidence_from_tx(tx) for tx in distinct_cluster),
                        review_question=(
                            "Were these related invoices for a single job split below the approval "
                            "threshold, or were they independently authorized?"
                        ),
                    )
                )
                i = j
            else:
                i += 1

    return findings, participants


def _check_reserve_drift(txs: tuple[Transaction, ...], policy: AuditPolicy) -> list[Finding]:
    findings: list[Finding] = []
    allowed_sorted = sorted(policy.reserve_allowed_categories)
    target_fund = policy.reserve_fund
    fund_label = target_fund.replace("_", " ")

    for tx in sorted(txs, key=lambda t: (t.date, t.transaction_id)):
        if tx.amount_cents <= 0 or tx.fund != target_fund:
            continue
        if tx.category == "internal_transfer":
            continue
        if tx.category in policy.reserve_allowed_categories:
            continue

        findings.append(
            Finding(
                finding_id=_group_finding_id("RESERVE_DRIFT", [tx]),
                rule_id="RESERVE_DRIFT",
                severity="review",
                priority=BASE_RULE_PRIORITY["RESERVE_DRIFT"],
                evidence_status="NOT_CHECKED",
                rationale=(
                    f"{fund_label.capitalize()} fund disbursement of {format_cents(tx.amount_cents)} to "
                    f"{tx.vendor} is categorized as {tx.category!r}, outside configured "
                    f"{fund_label} categories ({', '.join(allowed_sorted)})."
                ),
                calculation={
                    "amount_cents": tx.amount_cents,
                    "observed_category": tx.category,
                    "allowed_categories": allowed_sorted,
                },
                evidence=(_evidence_from_tx(tx),),
                review_question=(
                    f"Was this {fund_label}-fund payment authorized for {tx.category!r}, "
                    f"or was it misclassified from the operating fund?"
                ),
            )
        )

    return findings


def _prev_month(year: int, month: int) -> tuple[int, int]:
    if month == 1:
        return year - 1, 12
    return year, month - 1


def _check_fee_spike(
    txs: tuple[Transaction, ...], policy: AuditPolicy
) -> tuple[list[Finding], list[SkippedCheck]]:
    by_vendor_month: dict[str, dict[tuple[int, int], list[Transaction]]] = defaultdict(
        lambda: defaultdict(list)
    )
    vendor_display: dict[str, str] = {}

    for tx in txs:
        if tx.amount_cents > 0 and tx.category == policy.fee_spike_category:
            by_vendor_month[tx.vendor_norm][(tx.date.year, tx.date.month)].append(tx)
            vendor_display.setdefault(tx.vendor_norm, tx.vendor)

    findings: list[Finding] = []
    skipped: list[SkippedCheck] = []

    for vendor_norm in sorted(by_vendor_month):
        month_map = by_vendor_month[vendor_norm]
        all_months = sorted(month_map)
        for ym in all_months:
            current_txs = sorted(month_map[ym], key=lambda t: (t.date, t.transaction_id))
            if len(current_txs) != 1:
                skipped.append(
                    SkippedCheck(
                        rule_id="FEE_SPIKE",
                        scope=f"{vendor_display[vendor_norm]} ({ym[0]:04d}-{ym[1]:02d})",
                        reason=(
                            f"Expected exactly 1 positive {policy.fee_spike_category} entry in "
                            f"month, found {len(current_txs)}."
                        ),
                    )
                )
                continue

            # Gather the preceding N complete calendar months.
            baseline_months: list[tuple[int, int]] = []
            cursor = ym
            for _ in range(policy.fee_spike_baseline_months):
                cursor = _prev_month(*cursor)
                baseline_months.append(cursor)
            baseline_months.reverse()

            baseline_txs: list[Transaction] = []
            incomplete = False
            ambiguous = False
            for bm in baseline_months:
                b_list = month_map.get(bm, [])
                if len(b_list) == 0:
                    incomplete = True
                    break
                if len(b_list) > 1:
                    ambiguous = True
                    break
                baseline_txs.append(b_list[0])

            if incomplete:
                continue
            if ambiguous:
                skipped.append(
                    SkippedCheck(
                        rule_id="FEE_SPIKE",
                        scope=f"{vendor_display[vendor_norm]} ({ym[0]:04d}-{ym[1]:02d})",
                        reason="Ambiguous baseline: one or more preceding months had multiple fee entries.",
                    )
                )
                continue

            current_tx = current_txs[0]
            baseline_amounts = sorted(b.amount_cents for b in baseline_txs)
            n = len(baseline_amounts)
            if n % 2 == 1:
                median_twice_cents = 2 * baseline_amounts[n // 2]
            else:
                median_twice_cents = baseline_amounts[n // 2 - 1] + baseline_amounts[n // 2]

            # Exact doubled-integer comparisons avoid float/banker's rounding on even baselines.
            exceeds_pct = (
                current_tx.amount_cents * 200
                > median_twice_cents * (100 + policy.fee_spike_increase_percent)
            )
            meets_min_increase = (
                2 * current_tx.amount_cents - median_twice_cents
                >= 2 * policy.fee_spike_minimum_increase_cents
            )

            median_cents = median_twice_cents / 2
            median_display_cents = int(round(median_cents))
            increase_cents = current_tx.amount_cents - median_display_cents

            if exceeds_pct and meets_min_increase:
                pct_change = (
                    round(((2 * current_tx.amount_cents - median_twice_cents) / median_twice_cents) * 100, 2)
                    if median_twice_cents
                    else 0.0
                )
                evidence = tuple(_evidence_from_tx(b, role="baseline") for b in baseline_txs) + (
                    _evidence_from_tx(current_tx, role="flagged"),
                )
                findings.append(
                    Finding(
                        finding_id=_group_finding_id("FEE_SPIKE", [current_tx]),
                        rule_id="FEE_SPIKE",
                        severity="review",
                        priority=BASE_RULE_PRIORITY["FEE_SPIKE"],
                        evidence_status="NOT_CHECKED",
                        rationale=(
                            f"Monthly {policy.fee_spike_category} to {current_tx.vendor} rose to "
                            f"{format_cents(current_tx.amount_cents)}, up {format_cents(increase_cents)} "
                            f"({pct_change:.1f}%) over the prior {policy.fee_spike_baseline_months}-month "
                            f"median of {format_cents(median_display_cents)} (policy threshold: "
                            f">{policy.fee_spike_increase_percent}% and >= "
                            f"{format_cents(policy.fee_spike_minimum_increase_cents)})."
                        ),
                        calculation={
                            "observed_cents": current_tx.amount_cents,
                            "baseline_median_cents": median_display_cents,
                            "increase_cents": increase_cents,
                            "increase_percent_observed": pct_change,
                            "threshold_percent": policy.fee_spike_increase_percent,
                            "minimum_increase_cents": policy.fee_spike_minimum_increase_cents,
                            "baseline_months": policy.fee_spike_baseline_months,
                        },
                        evidence=evidence,
                        review_question=(
                            "Does the management contract or a board resolution authorize this fee increase?"
                        ),
                    )
                )

    return findings, skipped


def _check_missing_approval(txs: tuple[Transaction, ...], policy: AuditPolicy) -> list[Finding]:
    findings: list[Finding] = []
    for tx in sorted(txs, key=lambda t: (t.date, t.transaction_id)):
        if tx.amount_cents < policy.approval_threshold_cents:
            continue
        if tx.category in policy.approval_exempt_categories:
            continue
        if tx.approval_id:
            continue

        findings.append(
            Finding(
                finding_id=_group_finding_id("MISSING_APPROVAL", [tx]),
                rule_id="MISSING_APPROVAL",
                severity="review",
                priority=BASE_RULE_PRIORITY["MISSING_APPROVAL"],
                evidence_status="NOT_CHECKED",
                rationale=(
                    f"Expense of {format_cents(tx.amount_cents)} to {tx.vendor} meets or exceeds "
                    f"the {format_cents(policy.approval_threshold_cents)} board approval threshold "
                    f"with no approval_id recorded."
                ),
                calculation={
                    "observed_cents": tx.amount_cents,
                    "threshold_cents": policy.approval_threshold_cents,
                },
                evidence=(_evidence_from_tx(tx),),
                review_question=(
                    "Can the board locate meeting minutes or written authorization for this payment?"
                ),
            )
        )

    return findings


def _check_round_number_repeat(
    txs: tuple[Transaction, ...],
    policy: AuditPolicy,
    excluded_tx_ids: set[str],
) -> list[Finding]:
    buckets: dict[tuple[str, int], list[Transaction]] = defaultdict(list)

    for tx in txs:
        if tx.transaction_id in excluded_tx_ids:
            continue
        if tx.amount_cents < policy.round_repeat_minimum_cents:
            continue
        if tx.amount_cents % policy.round_repeat_multiple_cents != 0:
            continue
        if tx.approval_id:
            continue
        if not tx.invoice_id_norm:
            continue
        if tx.category in policy.round_repeat_exclude_categories:
            continue
        buckets[(tx.vendor_norm, tx.amount_cents)].append(tx)

    findings: list[Finding] = []
    window = timedelta(days=policy.round_repeat_window_days)

    for key in sorted(buckets):
        group = sorted(buckets[key], key=lambda t: (t.date, t.transaction_id))
        i = 0
        while i < len(group):
            anchor = group[i]
            j = i + 1
            while j < len(group) and (group[j].date - anchor.date) <= window:
                j += 1
            window_slice = group[i:j]

            seen_invoices: set[str] = set()
            distinct_cluster: list[Transaction] = []
            for tx in window_slice:
                if tx.invoice_id_norm not in seen_invoices:
                    seen_invoices.add(tx.invoice_id_norm)
                    distinct_cluster.append(tx)

            if len(distinct_cluster) >= policy.round_repeat_minimum_count:
                span_days = (distinct_cluster[-1].date - distinct_cluster[0].date).days
                findings.append(
                    Finding(
                        finding_id=_group_finding_id("ROUND_NUMBER_REPEAT", distinct_cluster),
                        rule_id="ROUND_NUMBER_REPEAT",
                        severity="review",
                        priority=BASE_RULE_PRIORITY["ROUND_NUMBER_REPEAT"],
                        evidence_status="NOT_CHECKED",
                        rationale=(
                            f"{len(distinct_cluster)} unapproved expenses of exact round amount "
                            f"{format_cents(distinct_cluster[0].amount_cents)} to "
                            f"{distinct_cluster[0].vendor} occurred within {span_days} days "
                            f"(policy threshold: >= {policy.round_repeat_minimum_count} payments "
                            f"within {policy.round_repeat_window_days} days)."
                        ),
                        calculation={
                            "count": len(distinct_cluster),
                            "amount_cents": distinct_cluster[0].amount_cents,
                            "total_cents": sum(t.amount_cents for t in distinct_cluster),
                            "span_days": span_days,
                            "window_days": policy.round_repeat_window_days,
                            "minimum_count": policy.round_repeat_minimum_count,
                        },
                        evidence=tuple(_evidence_from_tx(tx) for tx in distinct_cluster),
                        review_question=(
                            "Are itemized invoices or work orders on file supporting these "
                            "repeated round-dollar disbursements?"
                        ),
                    )
                )
                i = j
            else:
                i += 1

    return findings


def _check_self_approval(txs: tuple[Transaction, ...], policy: AuditPolicy) -> list[Finding]:
    """Flag positive disbursements where optional entered_by matches approved_by."""
    findings: list[Finding] = []
    for tx in sorted(txs, key=lambda t: (t.date, t.transaction_id)):
        if tx.amount_cents <= 0:
            continue
        if tx.category in policy.approval_exempt_categories:
            continue
        if not tx.entered_by_norm or not tx.approved_by_norm:
            continue
        if tx.entered_by_norm != tx.approved_by_norm:
            continue

        findings.append(
            Finding(
                finding_id=_group_finding_id("SELF_APPROVAL", [tx]),
                rule_id="SELF_APPROVAL",
                severity="review",
                priority=BASE_RULE_PRIORITY["SELF_APPROVAL"],
                evidence_status="NOT_CHECKED",
                rationale=(
                    f"Disbursement of {format_cents(tx.amount_cents)} to {tx.vendor} recorded "
                    "matching entered_by and approved_by values on the same transaction "
                    "(identifiers redacted), indicating a separation-of-duties control event."
                ),
                calculation={
                    "amount_cents": tx.amount_cents,
                    "control_event": "entered_by_matches_approved_by",
                },
                evidence=(_evidence_from_tx(tx),),
                review_question=(
                    "Did a second authorized officer independently review and co-approve this "
                    "disbursement in accordance with separation-of-duties policy?"
                ),
            )
        )
    return findings


def _check_pre_payout_bank_change(
    txs: tuple[Transaction, ...], policy: AuditPolicy
) -> list[Finding]:
    """Flag positive disbursements occurring within the configured window after a bank change."""
    findings: list[Finding] = []
    for tx in sorted(txs, key=lambda t: (t.date, t.transaction_id)):
        if tx.amount_cents <= 0:
            continue
        if tx.amount_cents < policy.bank_change_minimum_cents:
            continue
        if tx.category in policy.approval_exempt_categories:
            continue
        if tx.bank_account_changed_date is None:
            continue

        days_since = (tx.date - tx.bank_account_changed_date).days
        if 0 <= days_since <= policy.bank_change_window_days:
            findings.append(
                Finding(
                    finding_id=_group_finding_id("PRE_PAYOUT_BANK_CHANGE", [tx]),
                    rule_id="PRE_PAYOUT_BANK_CHANGE",
                    severity="review",
                    priority=BASE_RULE_PRIORITY["PRE_PAYOUT_BANK_CHANGE"],
                    evidence_status="NOT_CHECKED",
                    rationale=(
                        f"Disbursement of {format_cents(tx.amount_cents)} to {tx.vendor} occurred "
                        f"{days_since} day(s) after a recorded vendor bank-account change on "
                        f"{tx.bank_account_changed_date_raw} (policy review window: "
                        f"{policy.bank_change_window_days} days)."
                    ),
                    calculation={
                        "amount_cents": tx.amount_cents,
                        "days_since_bank_change": days_since,
                        "window_days": policy.bank_change_window_days,
                        "bank_account_changed_date": tx.bank_account_changed_date_raw,
                    },
                    evidence=(_evidence_from_tx(tx),),
                    review_question=(
                        "Was the vendor bank-account change verified via an independent callback "
                        "to a known contact before this payment was released?"
                    ),
                )
            )
    return findings


def run_audit(ledger: LoadedLedger, policy: AuditPolicy) -> AuditResult:
    """Run all deterministic internal audit rules and return sorted, reproducible results."""
    txs = ledger.transactions

    dup_findings, dup_ids = _check_dup_invoice(txs, policy)
    split_findings, split_ids = _check_split_threshold(txs, policy, dup_ids)
    reserve_findings = _check_reserve_drift(txs, policy)
    fee_findings, fee_skipped = _check_fee_spike(txs, policy)
    approval_findings = _check_missing_approval(txs, policy)
    round_findings = _check_round_number_repeat(txs, policy, dup_ids | split_ids)
    rules_evaluated: list[str] = [
        "DUP_INVOICE",
        "SPLIT_THRESHOLD",
        "RESERVE_DRIFT",
        "FEE_SPIKE",
        "MISSING_APPROVAL",
        "ROUND_NUMBER_REPEAT",
    ]
    self_approval_findings: list[Finding] = []
    if {"entered_by", "approved_by"}.issubset(ledger.available_columns):
        rules_evaluated.append("SELF_APPROVAL")
        self_approval_findings = _check_self_approval(txs, policy)

    bank_change_findings: list[Finding] = []
    if "bank_account_changed_date" in ledger.available_columns:
        rules_evaluated.append("PRE_PAYOUT_BANK_CHANGE")
        bank_change_findings = _check_pre_payout_bank_change(txs, policy)

    all_findings = (
        dup_findings
        + split_findings
        + reserve_findings
        + fee_findings
        + approval_findings
        + round_findings
        + self_approval_findings
        + bank_change_findings
    )

    rule_rank = {rule: idx for idx, rule in enumerate(RULE_ORDER)}
    all_findings.sort(
        key=lambda f: (PRIORITY_RANK[f.priority], rule_rank[f.rule_id], f.finding_id)
    )
    fee_skipped.sort(key=lambda s: (s.rule_id, s.scope))

    return AuditResult(
        findings=tuple(all_findings),
        skipped_checks=tuple(fee_skipped),
        rules_evaluated=tuple(rules_evaluated),
    )
