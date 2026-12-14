# Test layout

- Unit tests live beside the module or in the relevant app's test directory.
- Integration tests belong here when multiple application components need to
  be exercised together.
- Model tests belong here with deterministic fixtures and versioned artifacts;
  they must not invent predictions or evaluation results.

Phase 0 smoke tests currently live in `apps/web/src/` and
`services/api/tests/`.
