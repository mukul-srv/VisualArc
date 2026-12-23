---
paths:
  - "apps/web/e2e/**"
  - "apps/web/playwright.config.*"
---
# Web: E2E (Playwright)
- Run `npm run e2e` (line reporter). Never read raw output or `e2e-results/*` whole: grep `e2e-results/results.json` / `api.log` for the failing test name.
- Every e2e and `playwright-cli` session starts logged in via `e2e/.auth/<role>.json`. A login page means the state expired: rerun `npx playwright test --project=setup`. Never type a password.
- Selectors: getByRole/getByLabel/getByText/getByTestId only, never CSS classes. `pree2e` (`e2e/check-selectors.mjs`) enforces it. Specs are `*.e2e.ts` (vitest ignores them).
- Browser: Playwright specs/scripts first; Playwright CLI only if they cannot. Never Playwright MCP unless the user asks. API needs `DATABASE_URL` for a scratch DB (`visual_arc_agent`); Playwright refuses to start otherwise. It always starts its own API on :8000, so stop any running one first. Each run registers fresh `owner-<run>`/`viewer-<run>@e2e.test` users (`e2eEmail()` in `e2e/helpers.ts`).
- `visual.e2e.ts` compares Windows Chromium screenshots, so it is skipped in CI (`test.skip` on `CI`) and runs locally only; update with `npx playwright test visual --update-snapshots`. The weekly CI schedule runs the full e2e on Linux without it.
- The PlanEditor canvas is pointer-only: drawing and dragging by keyboard are out of scope (the panel fields and inspector are the keyboard route).
