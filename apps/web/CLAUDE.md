# apps/web (Next.js + Three.js viewer)

Browser viewer for engine output. Never duplicates parsing or geometry rules (those live in `services/api/`).

## Commands
- Dev: `npm run dev` · Test: `npm test` · Typecheck: `npm run typecheck`
- Lint: `npm run lint` · Build: `npm run build`
- `npm test` includes `workflow.test.ts`, which spawns the real API: `DATABASE_URL` must point at a migrated scratch DB, never `visual_arc` (the test fails otherwise).
- Next.js has breaking changes: read `node_modules/next/dist/docs/` first (see AGENTS.md).

## CSP
`src/proxy.ts` sends a per-request script nonce (`src/lib/csp.ts`), so the root layout renders every page at request time. An inline `<script>` needs that nonce; a new script, worker or WASM source must be allowed in `csp.ts`.

## Worktree tip
Fresh worktree: don't `npm ci` unless the lockfile differs from main. If `apps/web/package-lock.json` matches main, link main's deps (PowerShell, from repo root):
`New-Item -ItemType Junction -Path apps/web/node_modules -Target <main-repo>/apps/web/node_modules`
`next build` needs a real `npm ci` — Turbopack does not follow the junction.

## Plan editor
- Trace-assist: a floor made from an image (`TraceFloorForm`, Floors tab) opens in `PlanEditor` with an underlay (`UnderlayPanel`: opacity, hide, lock, two-point calibration, `src/lib/underlay.ts`); tracing tools stay off until the scale is saved. The picture is only a guide, nothing is detected.
- `PlanEditor` (project Floors tab, editor+) edits walls, doors/windows and room names; doors and windows are drawn by dragging along a wall (height/sill tool fields, empty = project default). All logic is pure in `src/lib/plan-edit.ts` (hit-test, snap, drag, op builders mirroring `engine/edits.py`, undo/redo, local preview); the preview only moves edited rectangles, the server re-derives everything on save (`saveEditsJob`) and a block saves nothing.

## E2E (Playwright)
- Run `npm run e2e` (line reporter). Never read raw output or `e2e-results/*` whole: grep `e2e-results/results.json` / `api.log` for the failing test name.
- Every e2e and `playwright-cli` session starts logged in via `e2e/.auth/<role>.json`. A login page means the state expired: rerun `npx playwright test --project=setup`. Never type a password.
- Selectors: getByRole/getByLabel/getByText/getByTestId only, never CSS classes. `pree2e` (`e2e/check-selectors.mjs`) enforces it. Specs are `*.e2e.ts` (vitest ignores them).
- Browser: Playwright CLI only. Never Playwright MCP unless the user asks. API needs `DATABASE_URL` for a scratch DB (`visual_arc_agent`); Playwright refuses to start otherwise. It always starts its own API on :8000, so stop any running one first. Each run registers fresh `owner-<run>`/`viewer-<run>@e2e.test` users (`e2eEmail()` in `e2e/helpers.ts`).
- `visual.e2e.ts` compares Windows Chromium screenshots, so it is skipped in CI (`test.skip` on `CI`) and runs locally only; update with `npx playwright test visual --update-snapshots`. The weekly CI schedule runs the full e2e on Linux without it.
- The PlanEditor canvas is pointer-only: drawing and dragging by keyboard are out of scope (the panel fields and inspector are the keyboard route).

## Workspace shell
- Everything signed-in runs in the shell under `/app` (`(workspace)` route group, `src/components/shell/`): menu bar, activity bar, Explorer tree, editor tabs (keep-alive, URL-synced via `src/lib/tabs.ts`), inspector (tabs in `src/components/shell/Inspector.tsx`; panels portal into its Properties and Provenance tabs through `src/components/shell/slots.tsx`; shown only for project, plan and model tabs), bottom panel (Issues | Jobs), status bar, mascot launcher. `/` is the public landing page (`src/app/page.tsx`); `/projects/:id`, `/new`, `/profile` are redirects in `next.config.ts` (`NEXT_PUBLIC_DEMO_ONLY=1`, the static demo host, redirects every account route to `/` and drops the API proxy); `/viewer?model=` is public (static files); `/viewer?share=` stays a standalone page around `ModelViewer`.
- One command registry (`src/lib/commands.ts`) feeds the menu bar, the palette, shortcuts and the mascot popover (no LLM). Add actions there, not in components. The mascot also answers canned questions (`src/lib/mascot-context.ts`) from the focused tab's Issues list and selected element (`useTabElement`); answers state only what those panels show.
- The old per-page nav (`AppNav`, `Breadcrumbs`) is gone: do not add page-level navigation to tab content.
- Menu bar is a real `role=menubar` (`src/components/shell/MenuBar.tsx`, `src/lib/menu-keys.ts`): Left/Right/Home/End between titles, Down/Enter/Space open, Up/Down inside a menu, Esc closes. Checkpoint e2e lives in `e2e/checkpoints.e2e.ts`.
