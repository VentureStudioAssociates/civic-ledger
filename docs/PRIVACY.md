# Privacy & Local-First Boundary

*Licensed under CC BY 4.0 (see `LICENSE-DOCS`).*

Small organizations (HOAs, housing co-ops, and volunteer-run nonprofits) hold sensitive financial records—homeowner names, vendor bank details, legal bills, and dispute memos—that should never be uploaded to third-party SaaS or cloud AI wrappers just to run basic internal controls.

## Architectural Guarantees (v0.1)

1. **Zero network calls in the core audit path.**
   - `civic-ledger validate`, `normalize`, `audit`, `demo`, and `explain` use Python 3.11+ standard library modules exclusively (`csv`, `decimal`, `datetime`, `statistics`, `tomllib`, `json`, `hashlib`, `argparse`).
   - There are no HTTP clients, telemetry hooks, model SDKs, or cloud API keys in the package.
   - `tests/test_privacy.py` verifies the full offline demo executes with socket networking disabled.

2. **Verifiable findings-only LLM boundary (`civic-ledger explain`).**
   - Raw ledger CSVs never cross into the AI explanation layer.
   - `civic-ledger explain` strictly validates that its input is a `.json` file conforming to the exact `audit_findings.json` schema (`schema_version = "0.1"`), rejecting CSVs, arbitrary JSON objects, and unexpected fields (such as raw bank account numbers or extra ledger columns).
   - Output is a plain-text prompt (`board_prompt.txt`) that a treasurer can inspect before piping into a local model (e.g., `ollama run llama3.2 < audit-output/board_prompt.txt`) or any user-controlled workflow.

3. **Deterministic reports remain authoritative.**
   - All arithmetic uses integer cents via `Decimal`.
   - Every finding cites exact CSV line numbers, `transaction_id`s, and SHA-256 hashes of both the input ledger and policy file so any board member can independently re-run and verify identical output.
