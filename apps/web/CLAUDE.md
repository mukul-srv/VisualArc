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

## Area reference
Auto-loads when you touch its files; Read it manually otherwise (e.g. before running e2e).

| Area | File |
|---|---|
| Workspace shell, command registry, menu bar | `.claude/rules/web-shell.md` |
| E2E and Playwright CLI | `.claude/rules/web-e2e.md` |
| Plan editor, trace-assist underlay | `.claude/rules/web-plan-editor.md` |
