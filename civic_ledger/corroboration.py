"""Opt-in offline public-record corroboration against local business-entity snapshots.

Strict boundary (docs/PRIVACY.md):
- Zero network calls; reads only explicit local CSV/JSON snapshot files.
- Public business-entity records only (contractor licenses, municipal permits, debarment/exclusions).
- Strict authoritative ID + jurisdiction matching: never name-only matching.
  Name-only or ambiguous matches always return INCONCLUSIVE rather than false CONTRADICTION.
"""

from __future__ import annotations

from collections import defaultdict
import csv
from dataclasses import dataclass, replace
from datetime import date
import hashlib
import io
import json
from pathlib import Path
import re

from civic_ledger.config import AuditPolicy
from civic_ledger.ledger import LoadedLedger, Transaction, format_cents, normalize_key
from civic_ledger.rules import (
    AuditResult,
    BASE_RULE_PRIORITY,
    CORROBORATION_RULE_ORDER,
    Finding,
    PRIORITY_RANK,
    RULE_ORDER,
    _evidence_from_tx,
    _group_finding_id,
    escalate_priority,
)

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

VENDOR_REQUIRED_COLUMNS: tuple[str, ...] = ("vendor", "jurisdiction")
VENDOR_OPTIONAL_COLUMNS: tuple[str, ...] = (
    "entity_id",
    "license_id",
    "permit_id",
    "requires_license",
    "requires_permit",
)
VENDOR_ALLOWED_COLUMNS: frozenset[str] = frozenset(
    VENDOR_REQUIRED_COLUMNS + VENDOR_OPTIONAL_COLUMNS
)

_EXCLUSION_ACTIVE_STATUSES: frozenset[str] = frozenset({"active"})
_EXCLUSION_INACTIVE_STATUSES: frozenset[str] = frozenset(
    {"inactive", "expired", "lifted", "terminated", "clear"}
)
_LICENSE_VALID_STATUSES: frozenset[str] = frozenset({"active"})
_LICENSE_CONFLICT_STATUSES: frozenset[str] = frozenset(
    {"expired", "revoked", "suspended", "inactive"}
)
_PERMIT_VALID_STATUSES: frozenset[str] = frozenset({"issued", "active", "finaled", "approved"})
_PERMIT_CONFLICT_STATUSES: frozenset[str] = frozenset(
    {"void", "revoked", "suspended", "denied", "expired", "inactive", "not_found"}
)


class CorroborationError(ValueError):
    """Raised when vendor registry or offline snapshot files are malformed or missing."""


@dataclass(frozen=True)
class VendorRecord:
    vendor: str
    vendor_norm: str
    jurisdiction: str
    jurisdiction_norm: str
    entity_id: str
    entity_id_norm: str
    license_id: str
    license_id_norm: str
    permit_id: str
    permit_id_norm: str
    requires_license: bool
    requires_permit: bool


@dataclass(frozen=True)
class LoadedVendorRegistry:
    by_vendor_norm: dict[str, VendorRecord]
    vendors_sha256: str


@dataclass(frozen=True)
class SnapshotRecord:
    record_id: str
    record_id_norm: str
    jurisdiction: str
    jurisdiction_norm: str
    business_name: str
    business_name_norm: str
    status: str
    effective_date: date | None
    issued_date: date | None
    expiration_date: date | None
    source: str
    as_of_date: str


@dataclass(frozen=True)
class SnapshotIndex:
    snapshot_type: str
    source: str
    as_of_date: str
    as_of: date | None
    by_id_jurisdiction: dict[tuple[str, str], tuple[SnapshotRecord, ...]]
    by_name_norm: dict[str, tuple[SnapshotRecord, ...]]
    jurisdictions: frozenset[str]


@dataclass(frozen=True)
class LoadedSnapshots:
    licenses: SnapshotIndex | None
    permits: SnapshotIndex | None
    exclusions: SnapshotIndex | None
    snapshots_sha256: str
    files_loaded: tuple[str, ...]


@dataclass(frozen=True)
class _CheckOutcome:
    rule_id: str
    status: str  # CORROBORATED, CONTRADICTION, INCONCLUSIVE, NOT_APPLICABLE
    note: str
    auth_id: str = ""
    jurisdiction: str = ""
    observed_status: str = ""
    snapshot_source: str = ""


def _parse_optional_date(raw: object, context: str) -> date | None:
    if raw is None or raw == "":
        return None
    if not isinstance(raw, str) or not _DATE_RE.match(raw.strip()):
        raise CorroborationError(f"{context}: invalid ISO date {raw!r}; expected YYYY-MM-DD")
    try:
        return date.fromisoformat(raw.strip())
    except ValueError as exc:
        raise CorroborationError(f"{context}: invalid calendar date {raw!r}") from exc


def _parse_optional_bool(raw: str, default: bool, context: str) -> bool:
    cleaned = raw.strip().casefold()
    if not cleaned:
        return default
    if cleaned in ("true", "yes", "1"):
        return True
    if cleaned in ("false", "no", "0"):
        return False
    raise CorroborationError(f"{context}: invalid boolean {raw!r}; expected true/false")


def load_vendor_registry(path: Path) -> LoadedVendorRegistry:
    """Load, validate, and hash an opt-in offline vendor registry CSV."""
    if not path.is_file():
        raise CorroborationError(f"Vendor registry file not found: {path}")

    raw_bytes = path.read_bytes()
    vendors_sha256 = hashlib.sha256(raw_bytes).hexdigest()

    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise CorroborationError(f"Vendor registry must be valid UTF-8: {exc}") from exc

    reader = csv.reader(io.StringIO(text, newline=""))
    rows = list(reader)
    if not rows:
        raise CorroborationError("Vendor registry CSV is empty")

    header = [c.strip() for c in rows[0]]
    if len(header) != len(set(header)):
        raise CorroborationError(f"Vendor registry CSV contains duplicate header columns: {header}")

    missing = [c for c in VENDOR_REQUIRED_COLUMNS if c not in header]
    if missing:
        raise CorroborationError(f"Vendor registry CSV missing required columns: {missing}")

    unknown = [c for c in header if c not in VENDOR_ALLOWED_COLUMNS]
    if unknown:
        raise CorroborationError(f"Vendor registry CSV contains unsupported columns: {unknown}")

    col_idx = {c: i for i, c in enumerate(header)}
    by_vendor_norm: dict[str, VendorRecord] = {}

    for line_no, raw_row in enumerate(rows[1:], start=2):
        if len(raw_row) != len(header):
            raise CorroborationError(
                f"Vendor registry row {line_no}: expected {len(header)} columns, found {len(raw_row)}"
            )

        def get(col: str) -> str:
            idx = col_idx.get(col)
            return raw_row[idx].strip() if idx is not None else ""

        vendor = get("vendor")
        if not vendor:
            raise CorroborationError(f"Vendor registry row {line_no}: vendor is required")
        vendor_norm = normalize_key(vendor)
        if vendor_norm in by_vendor_norm:
            raise CorroborationError(
                f"Vendor registry row {line_no}: duplicate vendor entry for {vendor!r}"
            )

        jurisdiction = get("jurisdiction")
        entity_id = get("entity_id")
        license_id = get("license_id")
        permit_id = get("permit_id")

        requires_license = _parse_optional_bool(
            get("requires_license"),
            default=bool(license_id),
            context=f"Vendor registry row {line_no} requires_license",
        )
        requires_permit = _parse_optional_bool(
            get("requires_permit"),
            default=bool(permit_id),
            context=f"Vendor registry row {line_no} requires_permit",
        )

        by_vendor_norm[vendor_norm] = VendorRecord(
            vendor=vendor,
            vendor_norm=vendor_norm,
            jurisdiction=jurisdiction,
            jurisdiction_norm=normalize_key(jurisdiction),
            entity_id=entity_id,
            entity_id_norm=normalize_key(entity_id),
            license_id=license_id,
            license_id_norm=normalize_key(license_id),
            permit_id=permit_id,
            permit_id_norm=normalize_key(permit_id),
            requires_license=requires_license,
            requires_permit=requires_permit,
        )

    return LoadedVendorRegistry(by_vendor_norm=by_vendor_norm, vendors_sha256=vendors_sha256)


def _load_snapshot_file(path: Path, id_field: str, expected_type: str) -> tuple[SnapshotIndex, str]:
    raw_bytes = path.read_bytes()
    file_hash = hashlib.sha256(raw_bytes).hexdigest()
    try:
        doc = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CorroborationError(f"Invalid JSON in snapshot {path.name}: {exc}") from exc

    if not isinstance(doc, dict):
        raise CorroborationError(f"Snapshot {path.name} must be a JSON object")

    snap_type = doc.get("snapshot_type")
    if snap_type != expected_type:
        raise CorroborationError(
            f"Snapshot {path.name} has snapshot_type {snap_type!r}; expected {expected_type!r}"
        )

    source = doc.get("source")
    as_of_date = doc.get("as_of_date")
    if not isinstance(source, str) or not source.strip():
        raise CorroborationError(f"Snapshot {path.name} requires a non-empty 'source' string")
    if not isinstance(as_of_date, str) or not _DATE_RE.match(as_of_date.strip()):
        raise CorroborationError(
            f"Snapshot {path.name} requires an ISO YYYY-MM-DD 'as_of_date'"
        )
    as_of_parsed = _parse_optional_date(as_of_date, f"Snapshot {path.name} as_of_date")
    assert as_of_parsed is not None

    records_raw = doc.get("records")
    if not isinstance(records_raw, list):
        raise CorroborationError(f"Snapshot {path.name} requires a 'records' list")

    by_id_jur: dict[tuple[str, str], list[SnapshotRecord]] = defaultdict(list)
    by_name: dict[str, list[SnapshotRecord]] = defaultdict(list)
    jurisdictions: set[str] = set()

    for idx, rec in enumerate(records_raw):
        if not isinstance(rec, dict):
            raise CorroborationError(f"Snapshot {path.name} record #{idx} must be an object")
        rec_id = rec.get(id_field)
        jur = rec.get("jurisdiction")
        status = rec.get("status")
        bname = rec.get("business_name", "")
        if not isinstance(rec_id, str) or not rec_id.strip():
            raise CorroborationError(
                f"Snapshot {path.name} record #{idx} missing required {id_field!r}"
            )
        if not isinstance(jur, str) or not jur.strip():
            raise CorroborationError(
                f"Snapshot {path.name} record #{idx} missing required 'jurisdiction'"
            )
        if not isinstance(status, str) or not status.strip():
            raise CorroborationError(
                f"Snapshot {path.name} record #{idx} missing required 'status'"
            )
        if not isinstance(bname, str):
            raise CorroborationError(
                f"Snapshot {path.name} record #{idx} 'business_name' must be a string"
            )

        eff_date = _parse_optional_date(
            rec.get("effective_date"), f"{path.name} record #{idx} effective_date"
        )
        issued_date = _parse_optional_date(
            rec.get("issued_date"), f"{path.name} record #{idx} issued_date"
        )
        exp_date = _parse_optional_date(
            rec.get("expiration_date"), f"{path.name} record #{idx} expiration_date"
        )

        jur_norm = normalize_key(jur)
        id_norm = normalize_key(rec_id)
        name_norm = normalize_key(bname)
        jurisdictions.add(jur_norm)

        item = SnapshotRecord(
            record_id=rec_id.strip(),
            record_id_norm=id_norm,
            jurisdiction=jur.strip(),
            jurisdiction_norm=jur_norm,
            business_name=bname.strip(),
            business_name_norm=name_norm,
            status=status.strip().casefold(),
            effective_date=eff_date,
            issued_date=issued_date,
            expiration_date=exp_date,
            source=source.strip(),
            as_of_date=as_of_date.strip(),
        )
        by_id_jur[(id_norm, jur_norm)].append(item)
        if name_norm:
            by_name[name_norm].append(item)

    return (
        SnapshotIndex(
            snapshot_type=expected_type,
            source=source.strip(),
            as_of_date=as_of_date.strip(),
            as_of=as_of_parsed,
            by_id_jurisdiction={k: tuple(v) for k, v in by_id_jur.items()},
            by_name_norm={k: tuple(v) for k, v in by_name.items()},
            jurisdictions=frozenset(jurisdictions),
        ),
        file_hash,
    )


def load_snapshots(directory: Path) -> LoadedSnapshots:
    """Load offline public-record snapshot JSON files from a local directory."""
    if not directory.is_dir():
        raise CorroborationError(f"Snapshots directory not found: {directory}")

    specs = (
        ("licenses.json", "license_id", "contractor_licenses"),
        ("permits.json", "permit_id", "municipal_permits"),
        ("exclusions.json", "entity_id", "public_exclusions"),
    )
    loaded: dict[str, SnapshotIndex | None] = {
        "licenses.json": None,
        "permits.json": None,
        "exclusions.json": None,
    }
    hash_entries: list[str] = []
    files_loaded: list[str] = []

    for filename, id_field, expected_type in specs:
        fpath = directory / filename
        if fpath.is_file():
            index, fhash = _load_snapshot_file(fpath, id_field, expected_type)
            loaded[filename] = index
            hash_entries.append(f"{filename}:{fhash}")
            files_loaded.append(filename)

    if not files_loaded:
        raise CorroborationError(
            f"No offline snapshot files found in {directory} "
            "(expected at least one of: licenses.json, permits.json, exclusions.json)"
        )

    combined_hash = hashlib.sha256("\n".join(sorted(hash_entries)).encode("utf-8")).hexdigest()
    return LoadedSnapshots(
        licenses=loaded["licenses.json"],
        permits=loaded["permits.json"],
        exclusions=loaded["exclusions.json"],
        snapshots_sha256=combined_hash,
        files_loaded=tuple(files_loaded),
    )


def _eval_exclusion_record(tx: Transaction, rec: SnapshotRecord) -> tuple[str, str, str]:
    """Evaluate a single authoritative exclusion snapshot record against tx.date."""
    if rec.status in _EXCLUSION_ACTIVE_STATUSES:
        if rec.expiration_date is not None and tx.date > rec.expiration_date:
            return (
                "CORROBORATED",
                f"exclusion expired {rec.expiration_date.isoformat()} (before {tx.date_raw})",
                "expired_before_tx",
            )
        if rec.effective_date is None:
            return (
                "INCONCLUSIVE",
                "active exclusion missing effective_date; historical coverage on transaction date uncertain",
                rec.status,
            )
        if tx.date < rec.effective_date:
            return (
                "CORROBORATED",
                f"exclusion not yet effective until {rec.effective_date.isoformat()}",
                "not_yet_effective",
            )
        return (
            "CONTRADICTION",
            f"active exclusion in effect on {tx.date_raw}",
            "active",
        )

    if rec.status == "expired":
        if rec.expiration_date is not None and tx.date > rec.expiration_date:
            return (
                "CORROBORATED",
                f"exclusion expired {rec.expiration_date.isoformat()} (before {tx.date_raw})",
                "expired",
            )
        if rec.effective_date is not None and tx.date < rec.effective_date:
            return (
                "CORROBORATED",
                f"exclusion not yet effective until {rec.effective_date.isoformat()}",
                "not_yet_effective",
            )
        if (
            rec.effective_date is not None
            and rec.expiration_date is not None
            and rec.effective_date <= tx.date <= rec.expiration_date
        ):
            return (
                "CONTRADICTION",
                f"exclusion was active on {tx.date_raw} (expired later on {rec.expiration_date.isoformat()})",
                "active",
            )
        return (
            "INCONCLUSIVE",
            "expired exclusion missing effective_date or expiration_date; historical coverage uncertain",
            rec.status,
        )

    if rec.status == "clear":
        if rec.effective_date is None:
            return (
                "INCONCLUSIVE",
                "clear exclusion missing effective_date; historical coverage on transaction date uncertain",
                rec.status,
            )
        if tx.date < rec.effective_date:
            return (
                "INCONCLUSIVE",
                f"clear exclusion not effective until {rec.effective_date.isoformat()} (after {tx.date_raw})",
                rec.status,
            )
        if rec.expiration_date is not None and tx.date > rec.expiration_date:
            return (
                "INCONCLUSIVE",
                f"clear exclusion expired {rec.expiration_date.isoformat()} (before {tx.date_raw})",
                rec.status,
            )
        return ("CORROBORATED", "clear", "clear")

    if rec.status in _EXCLUSION_INACTIVE_STATUSES:
        if rec.effective_date is not None and tx.date < rec.effective_date:
            return (
                "CORROBORATED",
                f"exclusion not yet effective until {rec.effective_date.isoformat()}",
                "not_yet_effective",
            )
        if rec.expiration_date is not None and tx.date > rec.expiration_date:
            return (
                "CORROBORATED",
                f"exclusion expired {rec.expiration_date.isoformat()} (before {tx.date_raw})",
                "expired_before_tx",
            )
        return (
            "INCONCLUSIVE",
            f"exclusion status {rec.status!r} has uncertain historical effective dates on {tx.date_raw}",
            rec.status,
        )

    return (
        "INCONCLUSIVE",
        f"unrecognized exclusion status {rec.status!r}",
        rec.status,
    )


def _eval_exclusion(
    tx: Transaction,
    vendor_rec: VendorRecord | None,
    snap: SnapshotIndex | None,
) -> _CheckOutcome | None:
    if snap is None:
        return None
    if vendor_rec is None:
        if tx.vendor_norm in snap.by_name_norm:
            return _CheckOutcome(
                rule_id="EXCLUSION_MATCH_REVIEW",
                status="INCONCLUSIVE",
                note=(
                    f"Name-only match for {tx.vendor!r} in exclusions snapshot rejected; "
                    "authoritative entity_id + jurisdiction required."
                ),
            )
        return None

    if not vendor_rec.entity_id_norm or not vendor_rec.jurisdiction_norm:
        if tx.vendor_norm in snap.by_name_norm:
            return _CheckOutcome(
                rule_id="EXCLUSION_MATCH_REVIEW",
                status="INCONCLUSIVE",
                note=(
                    f"Name-only match for {tx.vendor!r} in exclusions snapshot rejected; "
                    "authoritative entity_id + jurisdiction required."
                ),
            )
        return None

    if snap.as_of is None or snap.as_of < tx.date:
        return _CheckOutcome(
            rule_id="EXCLUSION_MATCH_REVIEW",
            status="INCONCLUSIVE",
            note=(
                f"Exclusion snapshot {snap.source} (as of {snap.as_of_date}) predates "
                f"transaction date {tx.date_raw}; manual verification required."
            ),
            auth_id=vendor_rec.entity_id,
            jurisdiction=vendor_rec.jurisdiction,
            snapshot_source=snap.source,
        )

    matches = snap.by_id_jurisdiction.get(
        (vendor_rec.entity_id_norm, vendor_rec.jurisdiction_norm), ()
    )
    if not matches:
        if tx.vendor_norm in snap.by_name_norm:
            return _CheckOutcome(
                rule_id="EXCLUSION_MATCH_REVIEW",
                status="INCONCLUSIVE",
                note=(
                    f"Name-only match for {tx.vendor!r} in exclusions snapshot rejected; "
                    f"authoritative entity {vendor_rec.entity_id} ({vendor_rec.jurisdiction}) "
                    "did not match."
                ),
                auth_id=vendor_rec.entity_id,
                jurisdiction=vendor_rec.jurisdiction,
                snapshot_source=snap.source,
            )
        if vendor_rec.jurisdiction_norm not in snap.jurisdictions:
            return _CheckOutcome(
                rule_id="EXCLUSION_MATCH_REVIEW",
                status="INCONCLUSIVE",
                note=(
                    f"Exclusion snapshot {snap.source} does not cover jurisdiction "
                    f"{vendor_rec.jurisdiction!r}."
                ),
                auth_id=vendor_rec.entity_id,
                jurisdiction=vendor_rec.jurisdiction,
                snapshot_source=snap.source,
            )
        return _CheckOutcome(
            rule_id="EXCLUSION_MATCH_REVIEW",
            status="CORROBORATED",
            note=(
                f"No active exclusion found for entity {vendor_rec.entity_id} "
                f"({vendor_rec.jurisdiction}) in {snap.source} (as of {snap.as_of_date})."
            ),
            auth_id=vendor_rec.entity_id,
            jurisdiction=vendor_rec.jurisdiction,
            observed_status="clear",
            snapshot_source=snap.source,
        )

    evaluated = [_eval_exclusion_record(tx, rec) for rec in matches]
    verdicts = {v for v, _, _ in evaluated}

    if len(verdicts) > 1 or "INCONCLUSIVE" in verdicts:
        return _CheckOutcome(
            rule_id="EXCLUSION_MATCH_REVIEW",
            status="INCONCLUSIVE",
            note=(
                f"Ambiguous or uncertain exclusion records for entity {vendor_rec.entity_id} "
                f"({vendor_rec.jurisdiction}) on {tx.date_raw}; manual verification required."
            ),
            auth_id=vendor_rec.entity_id,
            jurisdiction=vendor_rec.jurisdiction,
            snapshot_source=snap.source,
        )

    obs_status = sorted({st for _, _, st in evaluated})[0]
    if verdicts == {"CONTRADICTION"}:
        return _CheckOutcome(
            rule_id="EXCLUSION_MATCH_REVIEW",
            status="CONTRADICTION",
            note=(
                f"Authoritative entity {vendor_rec.entity_id} ({vendor_rec.jurisdiction}) "
                f"matched an active exclusion record in {snap.source} on {tx.date_raw}."
            ),
            auth_id=vendor_rec.entity_id,
            jurisdiction=vendor_rec.jurisdiction,
            observed_status=obs_status,
            snapshot_source=snap.source,
        )

    return _CheckOutcome(
        rule_id="EXCLUSION_MATCH_REVIEW",
        status="CORROBORATED",
        note=(
            f"Entity {vendor_rec.entity_id} ({vendor_rec.jurisdiction}) had no active exclusion "
            f"on {tx.date_raw} in {snap.source}."
        ),
        auth_id=vendor_rec.entity_id,
        jurisdiction=vendor_rec.jurisdiction,
        observed_status=obs_status,
        snapshot_source=snap.source,
    )


def _eval_license_record(tx: Transaction, rec: SnapshotRecord) -> tuple[str, str, str]:
    """Evaluate a single authoritative license snapshot record strictly against tx.date."""
    if rec.status not in _LICENSE_VALID_STATUSES and rec.status not in _LICENSE_CONFLICT_STATUSES:
        return ("INCONCLUSIVE", f"unrecognized status {rec.status!r}", rec.status)

    if rec.issued_date is not None and tx.date < rec.issued_date:
        return (
            "CONTRADICTION",
            f"not yet issued until {rec.issued_date.isoformat()}",
            "not_yet_issued",
        )
    if rec.effective_date is not None and tx.date < rec.effective_date:
        return (
            "CONTRADICTION",
            f"not yet effective until {rec.effective_date.isoformat()}",
            "not_yet_effective",
        )
    if rec.expiration_date is not None and tx.date > rec.expiration_date:
        return (
            "CONTRADICTION",
            f"expired {rec.expiration_date.isoformat()}",
            "expired",
        )

    start_dates = [d for d in (rec.issued_date, rec.effective_date) if d is not None]
    start_date = max(start_dates) if start_dates else None

    if rec.status in _LICENSE_VALID_STATUSES:
        if start_date is not None and rec.expiration_date is not None:
            return (
                "CORROBORATED",
                f"active ({start_date.isoformat()} to {rec.expiration_date.isoformat()})",
                "active",
            )
        return (
            "INCONCLUSIVE",
            "missing effective_date or expiration_date; historical license validity uncertain",
            rec.status,
        )

    if rec.status == "expired":
        if start_date is not None and rec.expiration_date is not None:
            return (
                "CORROBORATED",
                f"valid on {tx.date_raw} (expired later on {rec.expiration_date.isoformat()})",
                "valid_on_tx_date",
            )
        return (
            "INCONCLUSIVE",
            "expired license missing effective_date or expiration_date; historical validity uncertain",
            rec.status,
        )

    # revoked / suspended / inactive without a revocation/suspension date in schema
    return (
        "INCONCLUSIVE",
        f"license status {rec.status!r} lacks date boundaries proving it applied on {tx.date_raw}",
        rec.status,
    )


def _eval_license(
    tx: Transaction,
    vendor_rec: VendorRecord | None,
    snap: SnapshotIndex | None,
) -> _CheckOutcome | None:
    if snap is None or vendor_rec is None:
        return None
    if not vendor_rec.requires_license and not vendor_rec.license_id_norm:
        return None

    if not vendor_rec.license_id_norm or not vendor_rec.jurisdiction_norm:
        if tx.vendor_norm in snap.by_name_norm:
            return _CheckOutcome(
                rule_id="LICENSE_STATUS_CONFLICT",
                status="INCONCLUSIVE",
                note=(
                    f"Name-only match for {tx.vendor!r} in licenses snapshot rejected; "
                    "authoritative license_id + jurisdiction required."
                ),
            )
        return _CheckOutcome(
            rule_id="LICENSE_STATUS_CONFLICT",
            status="INCONCLUSIVE",
            note=(
                f"Missing authoritative license_id or jurisdiction for {tx.vendor!r}; "
                "contractor license could not be corroborated."
            ),
        )

    if snap.as_of is None or snap.as_of < tx.date:
        return _CheckOutcome(
            rule_id="LICENSE_STATUS_CONFLICT",
            status="INCONCLUSIVE",
            note=(
                f"License snapshot {snap.source} (as of {snap.as_of_date}) predates "
                f"transaction date {tx.date_raw}; manual verification required."
            ),
            auth_id=vendor_rec.license_id,
            jurisdiction=vendor_rec.jurisdiction,
            snapshot_source=snap.source,
        )

    matches = snap.by_id_jurisdiction.get(
        (vendor_rec.license_id_norm, vendor_rec.jurisdiction_norm), ()
    )
    if not matches:
        if tx.vendor_norm in snap.by_name_norm:
            return _CheckOutcome(
                rule_id="LICENSE_STATUS_CONFLICT",
                status="INCONCLUSIVE",
                note=(
                    f"Name-only match for {tx.vendor!r} in licenses snapshot rejected; "
                    f"authoritative license {vendor_rec.license_id} ({vendor_rec.jurisdiction}) "
                    "did not match."
                ),
                auth_id=vendor_rec.license_id,
                jurisdiction=vendor_rec.jurisdiction,
                snapshot_source=snap.source,
            )
        if vendor_rec.jurisdiction_norm not in snap.jurisdictions:
            return _CheckOutcome(
                rule_id="LICENSE_STATUS_CONFLICT",
                status="INCONCLUSIVE",
                note=(
                    f"License snapshot {snap.source} does not cover jurisdiction "
                    f"{vendor_rec.jurisdiction!r}."
                ),
                auth_id=vendor_rec.license_id,
                jurisdiction=vendor_rec.jurisdiction,
                snapshot_source=snap.source,
            )
        return _CheckOutcome(
            rule_id="LICENSE_STATUS_CONFLICT",
            status="INCONCLUSIVE",
            note=(
                f"License {vendor_rec.license_id} ({vendor_rec.jurisdiction}) not found in "
                f"{snap.source} (as of {snap.as_of_date})."
            ),
            auth_id=vendor_rec.license_id,
            jurisdiction=vendor_rec.jurisdiction,
            snapshot_source=snap.source,
        )

    evaluated = [_eval_license_record(tx, rec) for rec in matches]
    verdicts = {v for v, _, _ in evaluated}

    if len(verdicts) > 1 or "INCONCLUSIVE" in verdicts:
        return _CheckOutcome(
            rule_id="LICENSE_STATUS_CONFLICT",
            status="INCONCLUSIVE",
            note=(
                f"Ambiguous or uncertain license snapshot records for {vendor_rec.license_id} "
                f"({vendor_rec.jurisdiction}) on {tx.date_raw}; manual verification required."
            ),
            auth_id=vendor_rec.license_id,
            jurisdiction=vendor_rec.jurisdiction,
            snapshot_source=snap.source,
        )

    detail = "; ".join(sorted({d for _, d, _ in evaluated}))
    obs_status = sorted({st for _, _, st in evaluated})[0]

    if verdicts == {"CONTRADICTION"}:
        return _CheckOutcome(
            rule_id="LICENSE_STATUS_CONFLICT",
            status="CONTRADICTION",
            note=(
                f"License {vendor_rec.license_id} ({vendor_rec.jurisdiction}) status conflict on "
                f"{tx.date_raw}: {detail} per {snap.source}."
            ),
            auth_id=vendor_rec.license_id,
            jurisdiction=vendor_rec.jurisdiction,
            observed_status=obs_status,
            snapshot_source=snap.source,
        )

    return _CheckOutcome(
        rule_id="LICENSE_STATUS_CONFLICT",
        status="CORROBORATED",
        note=(
            f"License {vendor_rec.license_id} ({vendor_rec.jurisdiction}) verified valid on "
            f"{tx.date_raw} ({detail}) per {snap.source}."
        ),
        auth_id=vendor_rec.license_id,
        jurisdiction=vendor_rec.jurisdiction,
        observed_status=obs_status,
        snapshot_source=snap.source,
    )


def _eval_permit_record(tx: Transaction, rec: SnapshotRecord) -> tuple[str, str, str]:
    """Evaluate a single authoritative permit snapshot record strictly against tx.date."""
    if rec.status not in _PERMIT_VALID_STATUSES and rec.status not in _PERMIT_CONFLICT_STATUSES:
        return ("INCONCLUSIVE", f"unrecognized status {rec.status!r}", rec.status)

    if rec.issued_date is not None and tx.date < rec.issued_date:
        return (
            "CONTRADICTION",
            f"not yet issued until {rec.issued_date.isoformat()}",
            "not_yet_issued",
        )
    if rec.effective_date is not None and tx.date < rec.effective_date:
        return (
            "CONTRADICTION",
            f"not yet effective until {rec.effective_date.isoformat()}",
            "not_yet_effective",
        )
    if rec.expiration_date is not None and tx.date > rec.expiration_date:
        return (
            "CONTRADICTION",
            f"expired {rec.expiration_date.isoformat()}",
            "expired",
        )

    start_dates = [d for d in (rec.issued_date, rec.effective_date) if d is not None]
    start_date = max(start_dates) if start_dates else None

    if rec.status in _PERMIT_VALID_STATUSES:
        if start_date is not None and rec.expiration_date is not None:
            return (
                "CORROBORATED",
                f"{rec.status} ({start_date.isoformat()} to {rec.expiration_date.isoformat()})",
                rec.status,
            )
        return (
            "INCONCLUSIVE",
            "missing issued/effective or expiration date; historical permit validity uncertain",
            rec.status,
        )

    if rec.status == "expired":
        if start_date is not None and rec.expiration_date is not None:
            return (
                "CORROBORATED",
                f"valid on {tx.date_raw} (expired later on {rec.expiration_date.isoformat()})",
                "valid_on_tx_date",
            )
        return (
            "INCONCLUSIVE",
            "expired permit missing issued/effective or expiration date; historical validity uncertain",
            rec.status,
        )

    # void / revoked / suspended / denied / inactive / not_found without status date boundaries in schema
    return (
        "INCONCLUSIVE",
        f"permit status {rec.status!r} lacks date boundaries proving it applied on {tx.date_raw}",
        rec.status,
    )


def _eval_permit(
    tx: Transaction,
    vendor_rec: VendorRecord | None,
    snap: SnapshotIndex | None,
) -> _CheckOutcome | None:
    if snap is None or vendor_rec is None:
        return None
    if not vendor_rec.requires_permit and not vendor_rec.permit_id_norm:
        return None

    if not vendor_rec.permit_id_norm or not vendor_rec.jurisdiction_norm:
        if tx.vendor_norm in snap.by_name_norm:
            return _CheckOutcome(
                rule_id="PERMIT_NOT_CORROBORATED",
                status="INCONCLUSIVE",
                note=(
                    f"Name-only match for {tx.vendor!r} in permits snapshot rejected; "
                    "authoritative permit_id + jurisdiction required."
                ),
            )
        return _CheckOutcome(
            rule_id="PERMIT_NOT_CORROBORATED",
            status="INCONCLUSIVE",
            note=(
                f"Missing authoritative permit_id or jurisdiction for {tx.vendor!r}; "
                "building permit could not be corroborated."
            ),
        )

    if snap.as_of is None or snap.as_of < tx.date:
        return _CheckOutcome(
            rule_id="PERMIT_NOT_CORROBORATED",
            status="INCONCLUSIVE",
            note=(
                f"Permit snapshot {snap.source} (as of {snap.as_of_date}) predates "
                f"transaction date {tx.date_raw}; manual verification required."
            ),
            auth_id=vendor_rec.permit_id,
            jurisdiction=vendor_rec.jurisdiction,
            snapshot_source=snap.source,
        )

    matches = snap.by_id_jurisdiction.get(
        (vendor_rec.permit_id_norm, vendor_rec.jurisdiction_norm), ()
    )
    if not matches:
        if tx.vendor_norm in snap.by_name_norm:
            return _CheckOutcome(
                rule_id="PERMIT_NOT_CORROBORATED",
                status="INCONCLUSIVE",
                note=(
                    f"Name-only match for {tx.vendor!r} in permits snapshot rejected; "
                    f"authoritative permit {vendor_rec.permit_id} ({vendor_rec.jurisdiction}) "
                    "did not match."
                ),
                auth_id=vendor_rec.permit_id,
                jurisdiction=vendor_rec.jurisdiction,
                snapshot_source=snap.source,
            )
        if vendor_rec.jurisdiction_norm not in snap.jurisdictions:
            return _CheckOutcome(
                rule_id="PERMIT_NOT_CORROBORATED",
                status="INCONCLUSIVE",
                note=(
                    f"Permit snapshot {snap.source} does not cover jurisdiction "
                    f"{vendor_rec.jurisdiction!r}."
                ),
                auth_id=vendor_rec.permit_id,
                jurisdiction=vendor_rec.jurisdiction,
                snapshot_source=snap.source,
            )
        return _CheckOutcome(
            rule_id="PERMIT_NOT_CORROBORATED",
            status="CONTRADICTION",
            note=(
                f"Permit {vendor_rec.permit_id} ({vendor_rec.jurisdiction}) was not found "
                f"in {snap.source} (as of {snap.as_of_date})."
            ),
            auth_id=vendor_rec.permit_id,
            jurisdiction=vendor_rec.jurisdiction,
            observed_status="not_found",
            snapshot_source=snap.source,
        )

    evaluated = [_eval_permit_record(tx, rec) for rec in matches]
    verdicts = {v for v, _, _ in evaluated}

    if len(verdicts) > 1 or "INCONCLUSIVE" in verdicts:
        return _CheckOutcome(
            rule_id="PERMIT_NOT_CORROBORATED",
            status="INCONCLUSIVE",
            note=(
                f"Ambiguous or uncertain permit snapshot records for {vendor_rec.permit_id} "
                f"({vendor_rec.jurisdiction}) on {tx.date_raw}; manual verification required."
            ),
            auth_id=vendor_rec.permit_id,
            jurisdiction=vendor_rec.jurisdiction,
            snapshot_source=snap.source,
        )

    detail = "; ".join(sorted({d for _, d, _ in evaluated}))
    obs_status = sorted({st for _, _, st in evaluated})[0]

    if verdicts == {"CONTRADICTION"}:
        return _CheckOutcome(
            rule_id="PERMIT_NOT_CORROBORATED",
            status="CONTRADICTION",
            note=(
                f"Permit {vendor_rec.permit_id} ({vendor_rec.jurisdiction}) status conflict on "
                f"{tx.date_raw}: {detail} per {snap.source}."
            ),
            auth_id=vendor_rec.permit_id,
            jurisdiction=vendor_rec.jurisdiction,
            observed_status=obs_status,
            snapshot_source=snap.source,
        )

    return _CheckOutcome(
        rule_id="PERMIT_NOT_CORROBORATED",
        status="CORROBORATED",
        note=(
            f"Permit {vendor_rec.permit_id} ({vendor_rec.jurisdiction}) verified "
            f"{obs_status} on {tx.date_raw} ({detail}) per {snap.source}."
        ),
        auth_id=vendor_rec.permit_id,
        jurisdiction=vendor_rec.jurisdiction,
        observed_status=obs_status,
        snapshot_source=snap.source,
    )


def _evaluate_tx(
    tx: Transaction,
    registry: LoadedVendorRegistry,
    snapshots: LoadedSnapshots,
) -> list[_CheckOutcome]:
    vendor_rec = registry.by_vendor_norm.get(tx.vendor_norm)
    outcomes: list[_CheckOutcome] = []
    for fn, snap in (
        (_eval_exclusion, snapshots.exclusions),
        (_eval_license, snapshots.licenses),
        (_eval_permit, snapshots.permits),
    ):
        res = fn(tx, vendor_rec, snap)
        if res is not None:
            outcomes.append(res)
    return outcomes


def apply_corroboration(
    ledger: LoadedLedger,
    policy: AuditPolicy,
    result: AuditResult,
    registry: LoadedVendorRegistry,
    snapshots: LoadedSnapshots,
) -> AuditResult:
    """Enrich internal findings with offline corroboration and emit standalone conflict findings."""
    tx_by_id = {tx.transaction_id: tx for tx in ledger.transactions}

    # 1. Enrich existing internal findings with two-dimensional priority + evidence_status.
    enriched_findings: list[Finding] = []
    for finding in result.findings:
        flagged_txs = [
            tx_by_id[ev.transaction_id]
            for ev in finding.evidence
            if ev.role == "flagged" and ev.transaction_id in tx_by_id
        ]
        outcomes: list[_CheckOutcome] = []
        for tx in flagged_txs:
            outcomes.extend(_evaluate_tx(tx, registry, snapshots))

        notes = tuple(sorted({o.note for o in outcomes if o.note}))
        contradictions = [o for o in outcomes if o.status == "CONTRADICTION"]
        inconclusives = [o for o in outcomes if o.status == "INCONCLUSIVE"]
        corroborated = [o for o in outcomes if o.status == "CORROBORATED"]

        if contradictions:
            has_exclusion = any(o.rule_id == "EXCLUSION_MATCH_REVIEW" for o in contradictions)
            new_priority = escalate_priority(finding.priority, to_p0=has_exclusion)
            enriched_findings.append(
                replace(
                    finding,
                    priority=new_priority,
                    evidence_status="CONTRADICTION",
                    corroboration_notes=notes,
                )
            )
        elif inconclusives:
            enriched_findings.append(
                replace(
                    finding,
                    evidence_status="INCONCLUSIVE",
                    corroboration_notes=notes,
                )
            )
        elif corroborated:
            enriched_findings.append(
                replace(
                    finding,
                    evidence_status="CORROBORATED",
                    corroboration_notes=notes,
                )
            )
        else:
            enriched_findings.append(
                replace(
                    finding,
                    evidence_status="NOT_APPLICABLE",
                    corroboration_notes=(),
                )
            )

    # 2. Emit standalone corroboration conflict findings across all positive non-exempt expenses.
    grouped_conflicts: dict[
        tuple[str, str, str, str], list[tuple[Transaction, _CheckOutcome]]
    ] = defaultdict(list)

    for tx in sorted(ledger.transactions, key=lambda t: (t.date, t.transaction_id)):
        if tx.amount_cents <= 0:
            continue
        if tx.category in policy.approval_exempt_categories:
            continue
        for outcome in _evaluate_tx(tx, registry, snapshots):
            if outcome.status == "CONTRADICTION":
                key = (
                    outcome.rule_id,
                    tx.vendor_norm,
                    normalize_key(outcome.auth_id),
                    normalize_key(outcome.jurisdiction),
                )
                grouped_conflicts[key].append((tx, outcome))

    standalone_findings: list[Finding] = []
    for key in sorted(grouped_conflicts):
        rule_id, _vendor_norm, _id_norm, _jur_norm = key
        entries = grouped_conflicts[key]
        txs = [tx for tx, _ in entries]
        sample = entries[0][1]
        total_cents = sum(tx.amount_cents for tx in txs)
        notes = tuple(sorted({o.note for _, o in entries if o.note}))

        if rule_id == "LICENSE_STATUS_CONFLICT":
            rationale = (
                f"{len(txs)} disbursement(s) totaling {format_cents(total_cents)} to "
                f"{txs[0].vendor} occurred while authoritative contractor license "
                f"{sample.auth_id} ({sample.jurisdiction}) showed status "
                f"{sample.observed_status!r} in offline snapshot {sample.snapshot_source}."
            )
            review_q = (
                "Did the contractor hold a valid, active license covering these work dates, "
                "or was a renewed license certificate provided?"
            )
        elif rule_id == "PERMIT_NOT_CORROBORATED":
            rationale = (
                f"{len(txs)} disbursement(s) totaling {format_cents(total_cents)} to "
                f"{txs[0].vendor} referenced permit {sample.auth_id} ({sample.jurisdiction}) "
                f"which could not be corroborated (status: {sample.observed_status!r}) in "
                f"offline snapshot {sample.snapshot_source}."
            )
            review_q = (
                "Can the board confirm the municipal building permit number and inspection "
                "sign-off for this work?"
            )
        else:  # EXCLUSION_MATCH_REVIEW
            rationale = (
                f"{len(txs)} disbursement(s) totaling {format_cents(total_cents)} to "
                f"{txs[0].vendor} matched authoritative entity ID {sample.auth_id} "
                f"({sample.jurisdiction}) on an active public exclusion/debarment record "
                f"in offline snapshot {sample.snapshot_source}."
            )
            review_q = (
                "Has the board verified this entity's public exclusion/debarment status and "
                "eligibility under organizational procurement policy?"
            )

        standalone_findings.append(
            Finding(
                finding_id=_group_finding_id(rule_id, txs),
                rule_id=rule_id,
                severity="review",
                priority=BASE_RULE_PRIORITY[rule_id],
                evidence_status="CONTRADICTION",
                corroboration_notes=notes,
                rationale=rationale,
                calculation={
                    "count": len(txs),
                    "total_cents": total_cents,
                    "authoritative_id": sample.auth_id,
                    "jurisdiction": sample.jurisdiction,
                    "observed_status": sample.observed_status,
                },
                evidence=tuple(_evidence_from_tx(tx) for tx in txs),
                review_question=review_q,
            )
        )

    all_findings = enriched_findings + standalone_findings
    rule_rank = {rule: idx for idx, rule in enumerate(RULE_ORDER)}
    all_findings.sort(
        key=lambda f: (PRIORITY_RANK[f.priority], rule_rank[f.rule_id], f.finding_id)
    )

    evaluated_corroboration: list[str] = []
    if snapshots.exclusions is not None:
        evaluated_corroboration.append("EXCLUSION_MATCH_REVIEW")
    if snapshots.licenses is not None:
        evaluated_corroboration.append("LICENSE_STATUS_CONFLICT")
    if snapshots.permits is not None:
        evaluated_corroboration.append("PERMIT_NOT_CORROBORATED")

    rules_evaluated = tuple(
        r for r in RULE_ORDER if r in result.rules_evaluated or r in evaluated_corroboration
    )

    return AuditResult(
        findings=tuple(all_findings),
        skipped_checks=result.skipped_checks,
        rules_evaluated=rules_evaluated,
    )
