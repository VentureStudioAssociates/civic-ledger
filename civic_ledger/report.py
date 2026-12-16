"""Deterministic JSON, Markdown, and offline interactive HTML board report generation."""

from __future__ import annotations

from collections import Counter
import hashlib
import html
import json

from civic_ledger import SCHEMA_VERSION, __version__
from civic_ledger.config import AuditPolicy
from civic_ledger.ledger import LoadedLedger, format_cents
from civic_ledger.rules import AuditResult, EVIDENCE_STATUSES, PRIORITIES, RULE_ORDER

RULE_LABELS: dict[str, str] = {
    "DUP_INVOICE": "Duplicate Invoice",
    "SPLIT_THRESHOLD": "Split Below Approval Threshold",
    "RESERVE_DRIFT": "Restricted / Reserve Fund Drift",
    "FEE_SPIKE": "Management Fee Spike",
    "MISSING_APPROVAL": "Missing Board Approval",
    "ROUND_NUMBER_REPEAT": "Repeated Round-Dollar Payments",
    "SELF_APPROVAL": "Self-Approval Control Event",
    "PRE_PAYOUT_BANK_CHANGE": "Pre-Payout Bank-Account Change",
    "EXCLUSION_MATCH_REVIEW": "Public Exclusion / Debarment Match",
    "LICENSE_STATUS_CONFLICT": "Contractor License Status Conflict",
    "PERMIT_NOT_CORROBORATED": "Municipal Permit Not Corroborated",
}

RECOMMENDED_DOCUMENTS: dict[str, str] = {
    "DUP_INVOICE": "Original vendor invoice, check images or ACH receipts, and any vendor credit memo.",
    "SPLIT_THRESHOLD": "Work order or contract scope, both vendor invoices, and board authorization minutes.",
    "RESERVE_DRIFT": "Vendor invoice, fund transfer resolution, and reserve/restricted-fund policy.",
    "FEE_SPIKE": "Current management agreement, fee schedule addendum, and board approval minutes.",
    "MISSING_APPROVAL": "Signed contract or vendor invoice and board meeting minutes authorizing disbursement.",
    "ROUND_NUMBER_REPEAT": "Itemized vendor invoices, work orders, or service logs supporting each round payment.",
    "SELF_APPROVAL": "Dual-signature authorization log, board approval minutes, and separation-of-duties policy.",
    "PRE_PAYOUT_BANK_CHANGE": "Vendor bank-change callback verification log, remittance confirmation, and original invoice.",
    "EXCLUSION_MATCH_REVIEW": "Official public debarment/exclusion lookup record, vendor W-9/entity registration, and procurement policy.",
    "LICENSE_STATUS_CONFLICT": "State contractor license certificate covering the service dates and proof of renewal/insurance.",
    "PERMIT_NOT_CORROBORATED": "Municipal building permit copy, inspection sign-off card, and contractor scope of work.",
}

_HTML_CSS = """
:root {
  --bg: #f8fafc;
  --surface: #ffffff;
  --border: #cbd5e1;
  --text: #0f172a;
  --muted: #475569;
  --accent: #1d4ed8;
  --accent-soft: #eff6ff;
  --warn-bg: #fffbeb;
  --warn-border: #f59e0b;
  --ok: #15803d;
  --follow: #b45309;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  background: var(--bg);
  color: var(--text);
  line-height: 1.5;
}
.container { max-width: 1080px; margin: 0 auto; padding: 24px 20px 64px; }
.banner {
  background: #1e293b;
  color: #f8fafc;
  padding: 10px 16px;
  border-radius: 8px;
  font-size: 0.875rem;
  margin-bottom: 18px;
  display: flex;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
}
h1 { margin: 0 0 6px; font-size: 1.75rem; }
.subtitle { color: var(--muted); margin: 0 0 18px; }
.notice {
  background: var(--warn-bg);
  border-left: 4px solid var(--warn-border);
  padding: 12px 16px;
  border-radius: 6px;
  margin-bottom: 20px;
  font-size: 0.94rem;
}
.metrics {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
  gap: 12px;
  margin-bottom: 20px;
}
.metric {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 14px;
}
.metric .label { font-size: 0.8rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }
.metric .value { font-size: 1.5rem; font-weight: 700; margin-top: 4px; }
.toolbar {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  margin-bottom: 16px;
  padding: 12px;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 8px;
}
button, .file-btn {
  appearance: none;
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--text);
  padding: 7px 12px;
  border-radius: 6px;
  font-size: 0.875rem;
  cursor: pointer;
  font-weight: 500;
}
button.primary { background: var(--accent); border-color: var(--accent); color: #fff; }
button.active { background: var(--accent-soft); border-color: var(--accent); color: var(--accent); }
.filters { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 14px; }
.status-msg { font-size: 0.875rem; color: var(--muted); margin-left: auto; }
.card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 18px;
  margin-bottom: 16px;
  page-break-inside: avoid;
}
.card-head { display: flex; justify-content: space-between; align-items: baseline; flex-wrap: wrap; gap: 8px; margin-bottom: 8px; }
.badge {
  display: inline-block;
  font-size: 0.78rem;
  font-weight: 600;
  padding: 2px 8px;
  border-radius: 999px;
  background: var(--accent-soft);
  color: var(--accent);
}
.badges { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
.badge-p0 { background: #fef2f2; color: #991b1b; border: 1px solid #fca5a5; }
.badge-p1 { background: #fff7ed; color: #9a3412; border: 1px solid #fdba74; }
.badge-p2 { background: #fffbeb; color: #92400e; border: 1px solid #fcd34d; }
.badge-p3 { background: #f1f5f9; color: #334155; border: 1px solid #cbd5e1; }
.badge-ev-contradiction { background: #fef2f2; color: #b91c1c; border: 1px solid #fecaca; }
.badge-ev-corroborated { background: #f0fdf4; color: #166534; border: 1px solid #bbf7d0; }
.badge-ev-inconclusive { background: #fefce8; color: #854d0e; border: 1px solid #fef08a; }
.badge-ev-na { background: #f8fafc; color: #475569; border: 1px solid #cbd5e1; }
.badge-ev-unchecked { background: #f1f5f9; color: #475569; border: 1px solid #cbd5e1; }
.corrob-notes {
  background: #f8fafc;
  border-left: 3px solid #94a3b8;
  padding: 8px 12px;
  margin: 8px 0 10px;
  font-size: 0.86rem;
  color: var(--muted);
}
.corrob-notes ul { margin: 4px 0 0 18px; padding: 0; }
.question { font-weight: 600; margin: 10px 0 6px; }
.doc-hint { font-size: 0.88rem; color: var(--muted); margin: 0 0 12px; }
table { width: 100%; border-collapse: collapse; font-size: 0.88rem; margin: 10px 0 14px; }
th, td { text-align: left; padding: 7px 8px; border-bottom: 1px solid #e2e8f0; }
th { background: #f1f5f9; font-weight: 600; }
td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; }
.review-box {
  border-top: 1px solid #e2e8f0;
  padding-top: 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.radios { display: flex; flex-wrap: wrap; gap: 14px; font-size: 0.9rem; }
.radios label { display: inline-flex; align-items: center; gap: 5px; cursor: pointer; }
textarea.notes {
  width: 100%;
  min-height: 54px;
  padding: 8px 10px;
  border: 1px solid var(--border);
  border-radius: 6px;
  font-family: inherit;
  font-size: 0.88rem;
}
details.tech {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 12px 16px;
  margin-top: 24px;
}
details.tech summary { cursor: pointer; font-weight: 600; }
code { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.86em; }
.hidden { display: none !important; }
@media print {
  body { background: #fff; }
  .no-print { display: none !important; }
  .card { border-color: #94a3b8; box-shadow: none; }
  textarea.notes { border: 1px solid #94a3b8; }
}
""".strip()

_HTML_JS = """
(function () {
  const metaEl = document.getElementById("cl-meta");
  const meta = JSON.parse(metaEl.textContent);
  const VALID_DISPOSITIONS = new Set(["unreviewed", "verified", "needs_follow_up", "explained"]);
  const validIds = new Set(meta.finding_ids);
  const state = {};
  meta.finding_ids.forEach((id) => {
    state[id] = { disposition: "unreviewed", notes: "" };
  });

  let dirty = false;
  let activePriority = "ALL";
  let activeRule = "ALL";
  let activeStatus = "ALL";

  const statusEl = document.getElementById("cl-status");
  const reviewedEl = document.getElementById("cl-reviewed-count");

  function setStatus(msg) {
    statusEl.textContent = msg;
  }

  function updateSummary() {
    let reviewed = 0;
    meta.finding_ids.forEach((id) => {
      if (state[id].disposition !== "unreviewed") reviewed += 1;
    });
    reviewedEl.textContent = reviewed + " / " + meta.finding_ids.length;
  }

  function applyFilters() {
    document.querySelectorAll(".card[data-finding-id]").forEach((card) => {
      const id = card.getAttribute("data-finding-id");
      const prio = card.getAttribute("data-priority");
      const rule = card.getAttribute("data-rule-id");
      const disp = state[id].disposition;
      const prioOk = activePriority === "ALL" || prio === activePriority;
      const ruleOk = activeRule === "ALL" || rule === activeRule;
      const statusOk = activeStatus === "ALL" || disp === activeStatus;
      card.classList.toggle("hidden", !(prioOk && ruleOk && statusOk));
    });
  }

  document.querySelectorAll(".card[data-finding-id]").forEach((card) => {
    const id = card.getAttribute("data-finding-id");
    card.querySelectorAll('input[type="radio"]').forEach((radio) => {
      radio.addEventListener("change", () => {
        if (radio.checked && VALID_DISPOSITIONS.has(radio.value)) {
          state[id].disposition = radio.value;
          dirty = true;
          updateSummary();
          applyFilters();
          setStatus("Unsaved review changes in memory (export review notes to save).");
        }
      });
    });
    const ta = card.querySelector("textarea.notes");
    if (ta) {
      ta.addEventListener("input", () => {
        state[id].notes = ta.value;
        dirty = true;
        setStatus("Unsaved review changes in memory (export review notes to save).");
      });
    }
  });

  document.querySelectorAll("[data-filter-priority]").forEach((btn) => {
    btn.addEventListener("click", () => {
      activePriority = btn.getAttribute("data-filter-priority");
      document.querySelectorAll("[data-filter-priority]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      applyFilters();
    });
  });

  document.querySelectorAll("[data-filter-rule]").forEach((btn) => {
    btn.addEventListener("click", () => {
      activeRule = btn.getAttribute("data-filter-rule");
      document.querySelectorAll("[data-filter-rule]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      applyFilters();
    });
  });

  document.querySelectorAll("[data-filter-status]").forEach((btn) => {
    btn.addEventListener("click", () => {
      activeStatus = btn.getAttribute("data-filter-status");
      document.querySelectorAll("[data-filter-status]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      applyFilters();
    });
  });

  document.getElementById("cl-export").addEventListener("click", () => {
    const payload = {
      review_schema_version: "0.2",
      findings_sha256: meta.findings_sha256,
      ledger_sha256: meta.ledger_sha256,
      policy_sha256: meta.policy_sha256,
      dispositions: meta.finding_ids.map((id) => ({
        finding_id: id,
        disposition: state[id].disposition,
        notes: state[id].notes
      }))
    };
    const blob = new Blob([JSON.stringify(payload, null, 2) + "\\n"], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "review_notes.json";
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
    dirty = false;
    setStatus("Exported review_notes.json (bound to this report's SHA-256 hashes).");
  });

  const fileInput = document.getElementById("cl-import-input");
  document.getElementById("cl-import-btn").addEventListener("click", () => fileInput.click());
  fileInput.addEventListener("change", () => {
    const file = fileInput.files && fileInput.files[0];
    fileInput.value = "";
    if (!file) return;
    if (file.size > 1048576) {
      setStatus("Import rejected: review notes file exceeds 1 MB limit.");
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      try {
        const doc = JSON.parse(String(reader.result || ""));
        if (!doc || typeof doc !== "object" || doc.review_schema_version !== "0.2") {
          throw new Error("unsupported review_schema_version");
        }
        if (
          doc.findings_sha256 !== meta.findings_sha256 ||
          doc.ledger_sha256 !== meta.ledger_sha256 ||
          doc.policy_sha256 !== meta.policy_sha256
        ) {
          throw new Error("report SHA-256 hash mismatch (notes belong to a different audit run)");
        }
        if (!Array.isArray(doc.dispositions)) {
          throw new Error("missing dispositions array");
        }
        const seen = new Set();
        const nextState = {};
        doc.dispositions.forEach((entry) => {
          if (!entry || typeof entry !== "object") throw new Error("invalid disposition entry");
          const fid = entry.finding_id;
          if (typeof fid !== "string" || !validIds.has(fid)) throw new Error("unknown finding_id: " + fid);
          if (seen.has(fid)) throw new Error("duplicate finding_id: " + fid);
          seen.add(fid);
          if (!VALID_DISPOSITIONS.has(entry.disposition)) throw new Error("invalid disposition: " + entry.disposition);
          if (typeof entry.notes !== "string") throw new Error("notes must be plain text");
          nextState[fid] = { disposition: entry.disposition, notes: entry.notes };
        });
        meta.finding_ids.forEach((fid) => {
          state[fid] = nextState[fid] || { disposition: "unreviewed", notes: "" };
          const card = document.querySelector('.card[data-finding-id="' + fid + '"]');
          if (!card) return;
          card.querySelectorAll('input[type="radio"]').forEach((r) => {
            r.checked = r.value === state[fid].disposition;
          });
          const ta = card.querySelector("textarea.notes");
          if (ta) ta.value = state[fid].notes;
        });
        dirty = false;
        updateSummary();
        applyFilters();
        setStatus("Imported " + seen.size + " verified review notes.");
      } catch (err) {
        setStatus("Import rejected: " + err.message);
      }
    };
    reader.readAsText(file);
  });

  document.getElementById("cl-print").addEventListener("click", () => window.print());

  window.addEventListener("beforeunload", (ev) => {
    if (dirty) {
      ev.preventDefault();
      ev.returnValue = "";
    }
  });

  updateSummary();
})();
""".strip()


def build_findings_payload(
    ledger: LoadedLedger,
    policy: AuditPolicy,
    result: AuditResult,
) -> dict:
    """Build the authoritative machine-readable findings dictionary.

    Intentionally omits timestamps, machine paths, and environment-dependent metadata
    so identical inputs always produce byte-identical output.
    """
    return {
        "schema_version": SCHEMA_VERSION,
        "engine_version": __version__,
        "policy_name": policy.name,
        "policy_version": policy.version,
        "currency": policy.currency,
        "ledger_sha256": ledger.ledger_sha256,
        "policy_sha256": policy.policy_sha256,
        "rows_checked": len(ledger.transactions),
        "rules_evaluated": list(result.rules_evaluated),
        "findings": [finding.to_dict() for finding in result.findings],
        "skipped_checks": [skip.to_dict() for skip in result.skipped_checks],
    }


def render_json(payload: dict) -> str:
    """Serialize findings payload with deterministic formatting and trailing newline."""
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def _escape_md(text: str) -> str:
    return text.replace("|", "\\|").strip()


def render_markdown(payload: dict) -> str:
    """Render a deterministic, volunteer-board-readable Markdown audit report."""
    findings = payload["findings"]
    skipped = payload["skipped_checks"]
    counts = Counter(f["rule_id"] for f in findings)
    prio_counts = Counter(f["priority"] for f in findings)
    ev_counts = Counter(f["evidence_status"] for f in findings)
    skipped_rules = Counter(s["rule_id"] for s in skipped)
    evaluated_rules = payload["rules_evaluated"]

    prio_summary = ", ".join(f"`{p}`: {prio_counts.get(p, 0)}" for p in PRIORITIES)
    ev_summary = ", ".join(
        f"`{st}`: {ev_counts.get(st, 0)}" for st in EVIDENCE_STATUSES if ev_counts.get(st, 0) > 0
    ) or "`NOT_CHECKED`: 0"

    lines: list[str] = [
        "# Civic Ledger Self-Audit Report",
        "",
        "> **How to read this report:** Every item below is a deterministic prompt for human "
        "review generated entirely offline with zero AI math. A finding is a question for the "
        "board or treasurer to verify against source invoices and minutes — never a conclusion "
        "of wrongdoing.",
        "",
        "## Audit Provenance",
        "",
        "| Field | Value |",
        "|---|---|",
        f"| Engine | `civic-ledger` v{payload['engine_version']} (schema {payload['schema_version']}) |",
        f"| Policy | `{payload['policy_name']}` (v{payload['policy_version']}) |",
        f"| Rows Checked | {payload['rows_checked']} |",
        f"| Findings Flagged | {len(findings)} ({prio_summary}) |",
        f"| Evidence Statuses | {ev_summary} |",
        f"| Skipped Checks | {len(skipped)} |",
        f"| Ledger SHA-256 | `{payload['ledger_sha256']}` |",
        f"| Policy SHA-256 | `{payload['policy_sha256']}` |",
        "",
        "## Summary by Rule",
        "",
        "| Rule | Findings | Status |",
        "|---|---:|---|",
    ]

    for rule_id in evaluated_rules:
        c = counts.get(rule_id, 0)
        sk = skipped_rules.get(rule_id, 0)
        if c > 0 and sk > 0:
            status = f"Needs review (incomplete coverage: {sk} skipped)"
        elif c > 0:
            status = "Needs review"
        elif sk > 0:
            status = f"Incomplete coverage ({sk} skipped)"
        else:
            status = "No findings"
        lines.append(f"| `{rule_id}` | {c} | {status} |")

    lines.append("")
    lines.append("## Findings for Board Review")
    lines.append("")

    if not findings:
        lines.append("No transactions triggered any configured policy rule.")
        lines.append("")
    else:
        for idx, finding in enumerate(findings, start=1):
            lines.append(
                f"### {idx}. [{finding['priority']} | {finding['evidence_status']}] "
                f"`{finding['finding_id']}` (`{finding['rule_id']}`)"
            )
            lines.append("")
            lines.append(
                f"**Review Priority:** `{finding['priority']}` | "
                f"**Evidence Status:** `{finding['evidence_status']}`"
            )
            lines.append("")
            lines.append(f"**Rationale:** {finding['rationale']}")
            lines.append("")
            if finding.get("corroboration_notes"):
                lines.append("**Offline Corroboration:**")
                for note in finding["corroboration_notes"]:
                    lines.append(f"- {note}")
                lines.append("")
            lines.append(f"**Review question:** {finding['review_question']}")
            lines.append("")
            lines.append(
                "| CSV Line | Role | Tx ID | Date | Vendor | Invoice | Amount | Fund | Category | Description |"
            )
            lines.append("|---:|---|---|---|---|---|---:|---|---|---|")
            for ev in finding["evidence"]:
                desc = _escape_md(ev.get("description", "")) or "—"
                inv = _escape_md(ev["invoice_id"]) or "—"
                lines.append(
                    f"| {ev['row']} | {ev['role']} | `{ev['transaction_id']}` | {ev['date']} | "
                    f"{_escape_md(ev['vendor'])} | {inv} | {format_cents(ev['amount_cents'])} | "
                    f"{ev['fund']} | `{ev['category']}` | {desc} |"
                )
            lines.append("")

    lines.append("## What Was Checked & Skipped")
    lines.append("")
    lines.append(
        "- **Rules evaluated:** " + ", ".join(f"`{r}`" for r in payload["rules_evaluated"])
    )
    if skipped:
        lines.append("- **Skipped checks:**")
        for item in skipped:
            lines.append(f"  - `{item['rule_id']}` ({item['scope']}): {item['reason']}")
    else:
        lines.append("- **Skipped checks:** None.")
    lines.append(
        "- **Human verification checklist:** Confirm original vendor invoices, check images or "
        "bank statements, and board meeting minutes before taking action on any flagged row."
    )
    lines.append("")

    return "\n".join(lines)


def _sha256_b64(text: str) -> str:
    import base64

    digest = hashlib.sha256(text.encode("utf-8")).digest()
    return base64.b64encode(digest).decode("ascii")


def render_html(payload: dict) -> str:
    """Render a deterministic, self-contained, offline interactive HTML board review packet.

    Zero external assets, strict Content-Security-Policy with hashed inline style/script,
    and transaction descriptions excluded by default to minimize sensitive exposure.
    """
    findings = payload["findings"]
    skipped = payload["skipped_checks"]
    findings_json_str = render_json(payload)
    findings_sha256 = hashlib.sha256(findings_json_str.encode("utf-8")).hexdigest()

    meta_json = json.dumps(
        {
            "findings_sha256": findings_sha256,
            "ledger_sha256": payload["ledger_sha256"],
            "policy_sha256": payload["policy_sha256"],
            "finding_ids": [f["finding_id"] for f in findings],
        },
        separators=(",", ":"),
        ensure_ascii=False,
    ).replace("</", "<\\/")

    style_hash = _sha256_b64(_HTML_CSS)
    script_hash = _sha256_b64(_HTML_JS)
    csp = (
        "default-src 'none'; "
        f"style-src 'sha256-{style_hash}'; "
        f"script-src 'sha256-{script_hash}'; "
        "img-src 'none'; connect-src 'none'; font-src 'none'; frame-ancestors 'none'; base-uri 'none';"
    )

    counts = Counter(f["rule_id"] for f in findings)
    prio_counts = Counter(f["priority"] for f in findings)
    skipped_rules = Counter(s["rule_id"] for s in skipped)
    evaluated_rules = payload["rules_evaluated"]

    priority_filter_btns = [
        '<button type="button" class="active" data-filter-priority="ALL">All priorities</button>'
    ]
    for p in PRIORITIES:
        c = prio_counts.get(p, 0)
        if p == "P0" and c == 0:
            continue
        priority_filter_btns.append(
            f'<button type="button" data-filter-priority="{p}">{p} ({c})</button>'
        )

    rule_filter_btns = ['<button type="button" class="active" data-filter-rule="ALL">All rules</button>']
    for r in RULE_ORDER:
        c = counts.get(r, 0)
        if c > 0:
            label = html.escape(RULE_LABELS.get(r, r))
            rule_filter_btns.append(
                f'<button type="button" data-filter-rule="{html.escape(r)}">{label} ({c})</button>'
            )

    summary_rows: list[str] = []
    for r in evaluated_rules:
        c = counts.get(r, 0)
        sk = skipped_rules.get(r, 0)
        if c > 0 and sk > 0:
            st = f"Needs review (incomplete coverage: {sk} skipped)"
        elif c > 0:
            st = "Needs review"
        elif sk > 0:
            st = f"Incomplete coverage ({sk} skipped)"
        else:
            st = "No findings"
        summary_rows.append(
            f"<tr><td><code>{html.escape(r)}</code> — {html.escape(RULE_LABELS.get(r, r))}</td>"
            f'<td class="num">{c}</td><td>{html.escape(st)}</td></tr>'
        )

    ev_badge_class = {
        "CONTRADICTION": "badge-ev-contradiction",
        "CORROBORATED": "badge-ev-corroborated",
        "INCONCLUSIVE": "badge-ev-inconclusive",
        "NOT_APPLICABLE": "badge-ev-na",
        "NOT_CHECKED": "badge-ev-unchecked",
    }

    cards_html: list[str] = []
    if not findings:
        cards_html.append('<div class="card"><p>No transactions triggered any configured policy rule.</p></div>')
    else:
        for idx, f in enumerate(findings, start=1):
            fid = f["finding_id"]
            rid = f["rule_id"]
            prio = f["priority"]
            ev_status = f["evidence_status"]
            fid_esc = html.escape(fid)
            rid_esc = html.escape(rid)
            prio_esc = html.escape(prio)
            ev_status_esc = html.escape(ev_status)
            label_esc = html.escape(RULE_LABELS.get(rid, rid))
            doc_hint = html.escape(RECOMMENDED_DOCUMENTS.get(rid, "Verify against original source records."))
            prio_cls = f"badge-{prio.lower()}"
            ev_cls = ev_badge_class.get(ev_status, "badge-ev-unchecked")

            corrob_html = ""
            if f.get("corroboration_notes"):
                items = "".join(f"<li>{html.escape(n)}</li>" for n in f["corroboration_notes"])
                corrob_html = (
                    '<div class="corrob-notes"><strong>Offline public-record check:</strong>'
                    f"<ul>{items}</ul></div>"
                )

            ev_rows: list[str] = []
            for ev in f["evidence"]:
                inv = html.escape(ev["invoice_id"]) if ev["invoice_id"] else "—"
                ev_rows.append(
                    "<tr>"
                    f'<td class="num">{ev["row"]}</td>'
                    f"<td>{html.escape(ev['role'])}</td>"
                    f"<td><code>{html.escape(ev['transaction_id'])}</code></td>"
                    f"<td>{html.escape(ev['date'])}</td>"
                    f"<td>{html.escape(ev['vendor'])}</td>"
                    f"<td>{inv}</td>"
                    f'<td class="num">{html.escape(format_cents(ev["amount_cents"]))}</td>'
                    f"<td>{html.escape(ev['fund'])}</td>"
                    f"<td><code>{html.escape(ev['category'])}</code></td>"
                    "</tr>"
                )

            cards_html.append(
                f'<section class="card" data-finding-id="{fid_esc}" data-rule-id="{rid_esc}" '
                f'data-priority="{prio_esc}" data-evidence-status="{ev_status_esc}">'
                '<div class="card-head">'
                f"<div><strong>{idx}. {label_esc}</strong> <code>{fid_esc}</code></div>"
                '<div class="badges">'
                f'<span class="badge {prio_cls}">{prio_esc}</span>'
                f'<span class="badge {ev_cls}">{ev_status_esc}</span>'
                f'<span class="badge">{rid_esc}</span>'
                "</div>"
                "</div>"
                f"<p>{html.escape(f['rationale'])}</p>"
                f"{corrob_html}"
                f'<p class="question">Board question: {html.escape(f["review_question"])}</p>'
                f'<p class="doc-hint"><strong>Document to pull:</strong> {doc_hint}</p>'
                "<table><thead><tr>"
                '<th class="num">CSV Line</th><th>Role</th><th>Tx ID</th><th>Date</th>'
                '<th>Vendor</th><th>Invoice</th><th class="num">Amount</th><th>Fund</th><th>Category</th>'
                "</tr></thead><tbody>"
                + "".join(ev_rows)
                + "</tbody></table>"
                '<div class="review-box">'
                '<div class="radios">'
                f'<label><input type="radio" name="disp-{fid_esc}" value="unreviewed" checked> Unreviewed</label>'
                f'<label><input type="radio" name="disp-{fid_esc}" value="verified"> Verified</label>'
                f'<label><input type="radio" name="disp-{fid_esc}" value="needs_follow_up"> Needs follow-up</label>'
                f'<label><input type="radio" name="disp-{fid_esc}" value="explained"> Explained</label>'
                "</div>"
                f'<textarea class="notes" aria-label="Review notes for {fid_esc}" '
                'placeholder="Optional board review note (kept in memory until exported)..."></textarea>'
                "</div>"
                "</section>"
            )

    skipped_html = (
        "<p>None.</p>"
        if not skipped
        else "<ul>"
        + "".join(
            f"<li><code>{html.escape(s['rule_id'])}</code> ({html.escape(s['scope'])}): "
            f"{html.escape(s['reason'])}</li>"
            for s in skipped
        )
        + "</ul>"
    )

    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f'<meta http-equiv="Content-Security-Policy" content="{csp}">\n'
        "<title>Civic Ledger Board Review Report</title>\n"
        f"<style>{_HTML_CSS}</style>\n"
        "</head>\n"
        "<body>\n"
        '<div class="container">\n'
        '<div class="banner">'
        "<span><strong>CONFIDENTIAL — INTERNAL BOARD REVIEW</strong></span>"
        "<span>100% Offline &middot; Deterministic &middot; Zero External Requests</span>"
        "</div>\n"
        "<h1>Civic Ledger Self-Audit Board Packet</h1>\n"
        f'<p class="subtitle">Policy: <code>{html.escape(payload["policy_name"])}</code> '
        f'(v{html.escape(payload["policy_version"])}) &middot; Engine v{html.escape(payload["engine_version"])}</p>\n'
        '<div class="notice">'
        "<strong>Review prompts, never accusations:</strong> Every item below was flagged by transparent, "
        "deterministic rules with zero AI arithmetic. Verify original invoices, bank statements, and board "
        "minutes before drawing conclusions. Transaction descriptions are omitted from this packet by default."
        "</div>\n"
        '<div class="metrics">'
        f'<div class="metric"><div class="label">Rows Checked</div><div class="value">{payload["rows_checked"]}</div></div>'
        f'<div class="metric"><div class="label">Findings Flagged</div><div class="value">{len(findings)}</div></div>'
        f'<div class="metric"><div class="label">Skipped Checks</div><div class="value">{len(skipped)}</div></div>'
        f'<div class="metric"><div class="label">Reviewed</div><div class="value" id="cl-reviewed-count">0 / {len(findings)}</div></div>'
        "</div>\n"
        '<div class="toolbar no-print">'
        '<button type="button" class="primary" id="cl-export">Export review notes</button>'
        '<button type="button" id="cl-import-btn">Import review notes</button>'
        '<input type="file" id="cl-import-input" accept=".json,application/json" class="hidden">'
        '<button type="button" id="cl-print">Print board packet</button>'
        '<span class="status-msg" id="cl-status">Review state stays in memory until exported.</span>'
        "</div>\n"
        '<div class="filters no-print" aria-label="Filter by priority">'
        + "".join(priority_filter_btns)
        + "</div>\n"
        '<div class="filters no-print" aria-label="Filter by rule">'
        + "".join(rule_filter_btns)
        + "</div>\n"
        '<div class="filters no-print">'
        '<button type="button" class="active" data-filter-status="ALL">All statuses</button>'
        '<button type="button" data-filter-status="unreviewed">Unreviewed</button>'
        '<button type="button" data-filter-status="verified">Verified</button>'
        '<button type="button" data-filter-status="needs_follow_up">Needs follow-up</button>'
        '<button type="button" data-filter-status="explained">Explained</button>'
        "</div>\n"
        "<h2>Summary by Rule</h2>\n"
        '<table><thead><tr><th>Rule</th><th class="num">Findings</th><th>Status</th></tr></thead><tbody>'
        + "".join(summary_rows)
        + "</tbody></table>\n"
        "<h2>Findings for Board Review</h2>\n"
        + "".join(cards_html)
        + '<details class="tech"><summary>Technical Provenance &amp; Skipped Checks</summary>'
        f"<p><strong>Ledger SHA-256:</strong> <code>{html.escape(payload['ledger_sha256'])}</code></p>"
        f"<p><strong>Policy SHA-256:</strong> <code>{html.escape(payload['policy_sha256'])}</code></p>"
        f"<p><strong>Findings JSON SHA-256:</strong> <code>{html.escape(findings_sha256)}</code></p>"
        "<h3>Skipped Checks</h3>"
        + skipped_html
        + "</details>\n"
        "</div>\n"
        f'<script type="application/json" id="cl-meta">{meta_json}</script>\n'
        f"<script>{_HTML_JS}</script>\n"
        "</body>\n"
        "</html>\n"
    )
