"""Verifiable privacy boundary and BYO-LLM / Ollama board-briefing prompt generator."""

from __future__ import annotations

import json
import math
from pathlib import Path
import re

from civic_ledger import SCHEMA_VERSION
from civic_ledger.rules import EVIDENCE_STATUSES, PRIORITIES, RULE_ORDER

_HEX64_RE = re.compile(r"\A[0-9a-f]{64}\Z")

ALLOWED_TOP_LEVEL_KEYS: frozenset[str] = frozenset(
    {
        "schema_version",
        "engine_version",
        "policy_name",
        "policy_version",
        "currency",
        "ledger_sha256",
        "policy_sha256",
        "rows_checked",
        "rules_evaluated",
        "findings",
        "skipped_checks",
    }
)

ALLOWED_FINDING_KEYS: frozenset[str] = frozenset(
    {
        "finding_id",
        "rule_id",
        "severity",
        "priority",
        "evidence_status",
        "corroboration_notes",
        "rationale",
        "calculation",
        "evidence",
        "review_question",
    }
)

EVIDENCE_SCHEMA: dict[str, str] = {
    "row": "int",
    "transaction_id": "str",
    "date": "str",
    "vendor": "str",
    "invoice_id": "str",
    "amount_cents": "int",
    "category": "str",
    "fund": "str",
    "description": "str",
    "role": "str",
}

ALLOWED_EVIDENCE_ROLES: frozenset[str] = frozenset({"flagged", "baseline"})
ALLOWED_SKIPPED_KEYS: frozenset[str] = frozenset({"rule_id", "scope", "reason"})

ALLOWED_CALCULATION_SCHEMAS: dict[str, dict[str, str]] = {
    "DUP_INVOICE": {
        "count": "int",
        "amount_cents": "int",
        "span_days": "int",
        "window_days": "int",
    },
    "SPLIT_THRESHOLD": {
        "count": "int",
        "total_cents": "int",
        "threshold_cents": "int",
        "span_days": "int",
        "window_days": "int",
        "grouping_basis": "str",
    },
    "RESERVE_DRIFT": {
        "amount_cents": "int",
        "observed_category": "str",
        "allowed_categories": "list_str",
    },
    "FEE_SPIKE": {
        "observed_cents": "int",
        "baseline_median_cents": "int",
        "increase_cents": "int",
        "increase_percent_observed": "number",
        "threshold_percent": "int",
        "minimum_increase_cents": "int",
        "baseline_months": "int",
    },
    "MISSING_APPROVAL": {
        "observed_cents": "int",
        "threshold_cents": "int",
    },
    "ROUND_NUMBER_REPEAT": {
        "count": "int",
        "amount_cents": "int",
        "total_cents": "int",
        "span_days": "int",
        "window_days": "int",
        "minimum_count": "int",
    },
    "SELF_APPROVAL": {
        "amount_cents": "int",
        "control_event": "str",
    },
    "PRE_PAYOUT_BANK_CHANGE": {
        "amount_cents": "int",
        "days_since_bank_change": "int",
        "window_days": "int",
        "bank_account_changed_date": "str",
    },
    "EXCLUSION_MATCH_REVIEW": {
        "count": "int",
        "total_cents": "int",
        "authoritative_id": "str",
        "jurisdiction": "str",
        "observed_status": "str",
    },
    "LICENSE_STATUS_CONFLICT": {
        "count": "int",
        "total_cents": "int",
        "authoritative_id": "str",
        "jurisdiction": "str",
        "observed_status": "str",
    },
    "PERMIT_NOT_CORROBORATED": {
        "count": "int",
        "total_cents": "int",
        "authoritative_id": "str",
        "jurisdiction": "str",
        "observed_status": "str",
    },
}


class PrivacyBoundaryError(ValueError):
    """Raised when input to `explain` is not a strictly validated findings JSON document."""


def _matches_type(value: object, expected: str) -> bool:
    if isinstance(value, bool):
        return False
    if expected == "int":
        return isinstance(value, int)
    if expected == "number":
        return isinstance(value, (int, float)) and math.isfinite(value)
    if expected == "str":
        return isinstance(value, str)
    if expected == "list_str":
        return isinstance(value, list) and all(isinstance(item, str) for item in value)
    return False


def validate_findings_payload(payload: object) -> dict:
    """Enforce that only strictly validated structured findings JSON crosses into the LLM prompt layer."""
    if not isinstance(payload, dict):
        raise PrivacyBoundaryError("Findings input must be a JSON object")

    keys = set(payload.keys())
    unexpected = sorted(keys - ALLOWED_TOP_LEVEL_KEYS)
    if unexpected:
        raise PrivacyBoundaryError(
            f"Refusing input with unexpected top-level fields (privacy boundary): {unexpected}"
        )
    missing = sorted(ALLOWED_TOP_LEVEL_KEYS - keys)
    if missing:
        raise PrivacyBoundaryError(f"Findings JSON missing required fields: {missing}")

    if payload["schema_version"] != SCHEMA_VERSION:
        raise PrivacyBoundaryError(
            f"Unsupported schema_version {payload['schema_version']!r}; expected {SCHEMA_VERSION!r}"
        )

    for str_key in ("engine_version", "policy_name", "policy_version", "currency"):
        if not isinstance(payload[str_key], str) or not payload[str_key].strip():
            raise PrivacyBoundaryError(f"Findings JSON field {str_key!r} must be a non-empty string")

    for hash_key in ("ledger_sha256", "policy_sha256"):
        val = payload[hash_key]
        if not isinstance(val, str) or not _HEX64_RE.fullmatch(val):
            raise PrivacyBoundaryError(f"Findings JSON field {hash_key!r} must be a 64-char hex SHA-256")

    if not _matches_type(payload["rows_checked"], "int") or payload["rows_checked"] < 0:
        raise PrivacyBoundaryError("Findings JSON field 'rows_checked' must be a non-negative int")

    valid_rules = set(RULE_ORDER)
    rules_eval = payload["rules_evaluated"]
    if not isinstance(rules_eval, list) or not all(
        isinstance(r, str) and r in valid_rules for r in rules_eval
    ):
        raise PrivacyBoundaryError("Findings JSON field 'rules_evaluated' must list known rule IDs")

    findings = payload["findings"]
    if not isinstance(findings, list):
        raise PrivacyBoundaryError("Findings JSON field 'findings' must be a list")

    seen_finding_ids: set[str] = set()
    for idx, finding in enumerate(findings):
        if not isinstance(finding, dict):
            raise PrivacyBoundaryError(f"Finding #{idx} must be a JSON object")
        f_keys = set(finding.keys())
        f_extra = sorted(f_keys - ALLOWED_FINDING_KEYS)
        if f_extra:
            raise PrivacyBoundaryError(
                f"Finding #{idx} has unexpected fields (privacy boundary): {f_extra}"
            )
        f_missing = sorted(ALLOWED_FINDING_KEYS - f_keys)
        if f_missing:
            raise PrivacyBoundaryError(f"Finding #{idx} missing required fields: {f_missing}")

        for f_str in (
            "finding_id",
            "rule_id",
            "severity",
            "priority",
            "evidence_status",
            "rationale",
            "review_question",
        ):
            if not isinstance(finding[f_str], str) or not finding[f_str].strip():
                raise PrivacyBoundaryError(f"Finding #{idx} field {f_str!r} must be a non-empty string")

        if finding["priority"] not in PRIORITIES:
            raise PrivacyBoundaryError(
                f"Finding #{idx} has invalid priority {finding['priority']!r}"
            )
        if finding["evidence_status"] not in EVIDENCE_STATUSES:
            raise PrivacyBoundaryError(
                f"Finding #{idx} has invalid evidence_status {finding['evidence_status']!r}"
            )
        if not _matches_type(finding["corroboration_notes"], "list_str"):
            raise PrivacyBoundaryError(
                f"Finding #{idx} field 'corroboration_notes' must be list_str"
            )

        fid = finding["finding_id"]
        if fid in seen_finding_ids:
            raise PrivacyBoundaryError(f"Duplicate finding_id {fid!r} in findings payload")
        seen_finding_ids.add(fid)

        if finding["rule_id"] not in valid_rules:
            raise PrivacyBoundaryError(f"Finding #{idx} has unknown rule_id {finding['rule_id']!r}")

        calc = finding["calculation"]
        if not isinstance(calc, dict):
            raise PrivacyBoundaryError(f"Finding #{idx} calculation must be a JSON object")
        calc_schema = ALLOWED_CALCULATION_SCHEMAS[finding["rule_id"]]
        calc_extra = sorted(set(calc.keys()) - set(calc_schema.keys()))
        if calc_extra:
            raise PrivacyBoundaryError(
                f"Finding #{idx} calculation has unexpected fields (privacy boundary): {calc_extra}"
            )
        calc_missing = sorted(set(calc_schema.keys()) - set(calc.keys()))
        if calc_missing:
            raise PrivacyBoundaryError(
                f"Finding #{idx} calculation missing required fields: {calc_missing}"
            )
        for c_key, expected_type in calc_schema.items():
            if not _matches_type(calc[c_key], expected_type):
                raise PrivacyBoundaryError(
                    f"Finding #{idx} calculation.{c_key} must be {expected_type}"
                )

        evidence = finding["evidence"]
        if not isinstance(evidence, list) or not evidence:
            raise PrivacyBoundaryError(f"Finding #{idx} must include non-empty evidence list")
        allowed_ev_keys = set(EVIDENCE_SCHEMA.keys())
        for ev_idx, ev in enumerate(evidence):
            if not isinstance(ev, dict):
                raise PrivacyBoundaryError(f"Finding #{idx} evidence #{ev_idx} must be an object")
            ev_keys = set(ev.keys())
            ev_extra = sorted(ev_keys - allowed_ev_keys)
            if ev_extra:
                raise PrivacyBoundaryError(
                    f"Finding #{idx} evidence #{ev_idx} has unexpected fields: {ev_extra}"
                )
            ev_missing = sorted(allowed_ev_keys - ev_keys)
            if ev_missing:
                raise PrivacyBoundaryError(
                    f"Finding #{idx} evidence #{ev_idx} missing required fields: {ev_missing}"
                )
            for ev_field, ev_type in EVIDENCE_SCHEMA.items():
                if not _matches_type(ev[ev_field], ev_type):
                    raise PrivacyBoundaryError(
                        f"Finding #{idx} evidence #{ev_idx}.{ev_field} must be {ev_type}"
                    )
            if ev["role"] not in ALLOWED_EVIDENCE_ROLES:
                raise PrivacyBoundaryError(
                    f"Finding #{idx} evidence #{ev_idx}.role must be 'flagged' or 'baseline'"
                )

    skipped = payload["skipped_checks"]
    if not isinstance(skipped, list):
        raise PrivacyBoundaryError("Findings JSON field 'skipped_checks' must be a list")
    for idx, item in enumerate(skipped):
        if not isinstance(item, dict):
            raise PrivacyBoundaryError(f"Skipped check #{idx} must be a JSON object")
        s_keys = set(item.keys())
        if s_keys != ALLOWED_SKIPPED_KEYS:
            raise PrivacyBoundaryError(
                f"Skipped check #{idx} fields {sorted(s_keys)} do not match contract"
            )
        for s_field in ALLOWED_SKIPPED_KEYS:
            if not isinstance(item[s_field], str) or not item[s_field].strip():
                raise PrivacyBoundaryError(
                    f"Skipped check #{idx}.{s_field} must be a non-empty string"
                )

    return payload


def load_validated_findings(path: Path) -> dict:
    """Load and validate a findings JSON file, rejecting CSVs or arbitrary JSON."""
    if not path.is_file():
        raise PrivacyBoundaryError(f"Findings file not found: {path}")
    if path.suffix.lower() != ".json":
        raise PrivacyBoundaryError(
            f"Refusing non-JSON file {path.name!r}: `explain` only accepts validated audit_findings.json"
        )
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PrivacyBoundaryError(f"Input is not valid JSON: {exc}") from exc

    return validate_findings_payload(raw)


def generate_board_prompt(payload: dict) -> str:
    """Generate a self-contained volunteer-board briefing prompt from validated findings JSON.

    Note: Structured findings contain vendor names, dates, invoice IDs, and amounts from flagged
    rows (this is structured findings-only scoping, not anonymization).
    """
    validated = validate_findings_payload(payload)
    findings_json = json.dumps(validated, indent=2, ensure_ascii=False)

    return (
        "You are assisting a volunteer board treasurer with a plain-English summary of a "
        "deterministic financial self-audit.\n\n"
        "STRICT RULES:\n"
        "1. Use ONLY the structured findings JSON provided below. Do not invent transactions, "
        "vendors, amounts, or causes.\n"
        "2. Do not recalculate totals or override the deterministic figures.\n"
        "3. Every bullet must cite the exact `finding_id`, CSV `row` number(s), `transaction_id`, "
        "date, vendor, and dollar amount.\n"
        "4. Treat every item as a neutral review question for human verification — NEVER accuse "
        "anyone of fraud or misconduct.\n"
        "5. Output three short sections:\n"
        "   - Executive Summary (3-5 sentences for non-accountant board members)\n"
        "   - Priority Review Checklist (grouped by rule, with exact citations and the document "
        "to pull: invoice, contract, or board minutes)\n"
        "   - Scope & Limitations (note `rows_checked`, any `skipped_checks`, and that the "
        "deterministic report remains authoritative)\n\n"
        "STRUCTURED AUDIT FINDINGS JSON:\n"
        "```json\n"
        f"{findings_json}\n"
        "```\n"
    )
