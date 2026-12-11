---
paths:
  - "services/api/tests/**"
  - "apps/web/**/*.test.*"
---
# Testing rules
- Every task needs acceptance criteria and relevant tests.
- Run the relevant tests locally before accepting work; CI runs the full suite (the merge gate).
- API: `cd services/api && uv run pytest`. Web: `cd apps/web && npm test`.
- Never weaken tests to hide bugs. Never hardcode fixture coordinates to pass.
