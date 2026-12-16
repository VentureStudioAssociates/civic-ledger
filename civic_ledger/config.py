"""TOML audit policy loading and validation."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path
import tomllib

DEFAULT_FUNDS: tuple[str, ...] = ("operating", "reserve")
DEFAULT_RESTRICTED_FUND: str = "reserve"
DEFAULT_BANK_CHANGE_WINDOW_DAYS: int = 14
DEFAULT_BANK_CHANGE_MINIMUM_CENTS: int = 0


class ConfigError(ValueError):
    """Raised when a policy TOML file is missing required keys or has invalid values."""


@dataclass(frozen=True)
class AuditPolicy:
    name: str
    version: str
    currency: str
    categories: frozenset[str]
    funds: frozenset[str]
    approval_threshold_cents: int
    approval_exempt_categories: frozenset[str]
    duplicate_window_days: int
    split_window_days: int
    split_fallback_to_category: bool
    split_fallback_exclude_categories: frozenset[str]
    reserve_fund: str
    reserve_allowed_categories: frozenset[str]
    fee_spike_category: str
    fee_spike_baseline_months: int
    fee_spike_increase_percent: int
    fee_spike_minimum_increase_cents: int
    round_repeat_window_days: int
    round_repeat_minimum_count: int
    round_repeat_minimum_cents: int
    round_repeat_multiple_cents: int
    round_repeat_exclude_categories: frozenset[str]
    policy_sha256: str
    bank_change_window_days: int = DEFAULT_BANK_CHANGE_WINDOW_DAYS
    bank_change_minimum_cents: int = DEFAULT_BANK_CHANGE_MINIMUM_CENTS


def _require_section(data: dict, key: str) -> dict:
    section = data.get(key)
    if not isinstance(section, dict):
        raise ConfigError(f"Policy missing required section [{key}]")
    return section


def _require_pos_int(section: dict, key: str, section_name: str, minimum: int = 1) -> int:
    val = section.get(key)
    if isinstance(val, bool) or not isinstance(val, int) or val < minimum:
        raise ConfigError(
            f"Policy [{section_name}].{key} must be an integer >= {minimum}"
        )
    return val


def _require_str_list(section: dict, key: str, section_name: str) -> frozenset[str]:
    val = section.get(key)
    if not isinstance(val, list) or not all(isinstance(x, str) and x.strip() for x in val):
        raise ConfigError(
            f"Policy [{section_name}].{key} must be a list of non-empty strings"
        )
    return frozenset(x.strip() for x in val)


def load_policy(path: Path) -> AuditPolicy:
    """Load, validate, and hash a TOML audit policy file."""
    if not path.is_file():
        raise ConfigError(f"Policy file not found: {path}")

    raw_bytes = path.read_bytes()
    policy_sha256 = hashlib.sha256(raw_bytes).hexdigest()

    try:
        data = tomllib.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"Invalid TOML in {path}: {exc}") from exc

    policy_sec = _require_section(data, "policy")
    approval_sec = _require_section(data, "approval")
    dup_sec = _require_section(data, "duplicate")
    split_sec = _require_section(data, "split")
    reserve_sec = _require_section(data, "reserve")
    fee_sec = _require_section(data, "fee_spike")
    round_sec = _require_section(data, "round_repeat")

    bank_change_sec = data.get("bank_change")
    if bank_change_sec is None:
        bank_change_window_days = DEFAULT_BANK_CHANGE_WINDOW_DAYS
        bank_change_minimum_cents = DEFAULT_BANK_CHANGE_MINIMUM_CENTS
    else:
        if not isinstance(bank_change_sec, dict):
            raise ConfigError("Policy [bank_change] must be a TOML table")
        bank_change_window_days = (
            _require_pos_int(bank_change_sec, "window_days", "bank_change", minimum=0)
            if "window_days" in bank_change_sec
            else DEFAULT_BANK_CHANGE_WINDOW_DAYS
        )
        bank_change_minimum_cents = (
            _require_pos_int(bank_change_sec, "minimum_cents", "bank_change", minimum=0)
            if "minimum_cents" in bank_change_sec
            else DEFAULT_BANK_CHANGE_MINIMUM_CENTS
        )

    name = policy_sec.get("name")
    version = policy_sec.get("version")
    currency = policy_sec.get("currency")
    if not all(isinstance(v, str) and v.strip() for v in (name, version, currency)):
        raise ConfigError("Policy [policy] requires non-empty name, version, and currency")

    categories = _require_str_list(policy_sec, "categories", "policy")
    if "funds" in policy_sec:
        funds = _require_str_list(policy_sec, "funds", "policy")
        if not funds:
            raise ConfigError("Policy [policy].funds must not be empty")
    else:
        funds = frozenset(DEFAULT_FUNDS)

    reserve_fund = reserve_sec.get("fund", DEFAULT_RESTRICTED_FUND)
    if not isinstance(reserve_fund, str) or not reserve_fund.strip():
        raise ConfigError("Policy [reserve].fund must be a non-empty string")
    reserve_fund = reserve_fund.strip()
    if reserve_fund not in funds:
        raise ConfigError(
            f"Policy [reserve].fund {reserve_fund!r} is not listed in [policy].funds: {sorted(funds)}"
        )

    approval_exempt = _require_str_list(approval_sec, "exempt_categories", "approval")
    reserve_allowed = _require_str_list(reserve_sec, "allowed_categories", "reserve")
    round_exclude = _require_str_list(round_sec, "exclude_categories", "round_repeat")

    fallback_to_category = split_sec.get("fallback_to_category", True)
    if not isinstance(fallback_to_category, bool):
        raise ConfigError("Policy [split].fallback_to_category must be a boolean")
    split_fallback_exclude = _require_str_list(
        split_sec, "fallback_exclude_categories", "split"
    )

    fee_category = fee_sec.get("category")
    if not isinstance(fee_category, str) or not fee_category.strip():
        raise ConfigError("Policy [fee_spike].category must be a non-empty string")
    fee_category = fee_category.strip()

    for label, subset in (
        ("approval.exempt_categories", approval_exempt),
        ("split.fallback_exclude_categories", split_fallback_exclude),
        ("reserve.allowed_categories", reserve_allowed),
        ("round_repeat.exclude_categories", round_exclude),
        ("fee_spike.category", frozenset({fee_category})),
    ):
        unknown = sorted(subset - categories)
        if unknown:
            raise ConfigError(
                f"Policy {label} references unknown categories not in [policy].categories: {unknown}"
            )

    return AuditPolicy(
        name=name.strip(),
        version=version.strip(),
        currency=currency.strip(),
        categories=categories,
        funds=funds,
        approval_threshold_cents=_require_pos_int(approval_sec, "threshold_cents", "approval"),
        approval_exempt_categories=approval_exempt,
        duplicate_window_days=_require_pos_int(dup_sec, "window_days", "duplicate"),
        split_window_days=_require_pos_int(split_sec, "window_days", "split"),
        split_fallback_to_category=fallback_to_category,
        split_fallback_exclude_categories=split_fallback_exclude,
        reserve_fund=reserve_fund,
        reserve_allowed_categories=reserve_allowed,
        fee_spike_category=fee_category,
        fee_spike_baseline_months=_require_pos_int(fee_sec, "baseline_months", "fee_spike"),
        fee_spike_increase_percent=_require_pos_int(fee_sec, "increase_percent", "fee_spike"),
        fee_spike_minimum_increase_cents=_require_pos_int(
            fee_sec, "minimum_increase_cents", "fee_spike", minimum=0
        ),
        round_repeat_window_days=_require_pos_int(round_sec, "window_days", "round_repeat"),
        round_repeat_minimum_count=_require_pos_int(
            round_sec, "minimum_count", "round_repeat", minimum=2
        ),
        round_repeat_minimum_cents=_require_pos_int(round_sec, "minimum_cents", "round_repeat"),
        round_repeat_multiple_cents=_require_pos_int(round_sec, "multiple_cents", "round_repeat"),
        round_repeat_exclude_categories=round_exclude,
        policy_sha256=policy_sha256,
        bank_change_window_days=bank_change_window_days,
        bank_change_minimum_cents=bank_change_minimum_cents,
    )
