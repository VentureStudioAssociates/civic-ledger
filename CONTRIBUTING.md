# Contributing to Civic Ledger

Thank you for helping build transparent, local-first financial self-audit infrastructure for small organizations.

## Licensing

- **Code and tests** (`civic_ledger/`, `tests/`): licensed under **Apache-2.0** (`LICENSE`).
- **Policies, rules documentation, guides, and synthetic fixtures** (`rules/`, `docs/`, `examples/`, `README.md`, `CONTRIBUTING.md`): licensed under **CC BY 4.0** (`LICENSE-DOCS`).

By submitting a pull request, you agree that your contribution is licensed under the corresponding license above.

## How to Add a New Audit Rule

Every rule in Civic Ledger must be **deterministic, auditable, and backed by synthetic boundary tests**:

1. **Define policy parameters** in `rules/default.toml` and load/validate them in `civic_ledger/config.py`.
2. **Implement the rule** as a pure function in `civic_ledger/rules.py` using integer cents (`amount_cents`), returning `Finding` objects with:
   - deterministic `finding_id`
   - explicit `calculation` dict showing observed values and policy thresholds
   - exact `evidence` rows with CSV line numbers and `role` (`"flagged"` or `"baseline"`)
   - a neutral `review_question` (never an accusation of wrongdoing)
3. **Document the rule** in `rules/RULES.md`, including its false-positive guards.
4. **Add boundary and near-miss tests** in `tests/test_rules.py` covering below-threshold, exact-threshold, above-threshold, and clean near-miss cases.
5. **Never commit real financial data** or PII. All test fixtures must be 100% synthetic.

## Running Tests Locally

```bash
pip install -e ".[dev]"
pytest
python -m civic_ledger demo
```

Keep runtime dependencies at **zero** (Python 3.11+ standard library only).
