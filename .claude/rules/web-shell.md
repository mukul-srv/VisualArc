---
paths:
  - "apps/web/src/components/shell/**"
  - "apps/web/src/app/(workspace)/**"
  - "apps/web/src/lib/commands.ts"
  - "apps/web/src/lib/menu-keys.ts"
---
# Web: Workspace shell
- Everything signed-in runs in the shell under `/app` (`(workspace)` route group, `src/components/shell/`): menu bar, activity bar, Explorer tree, editor tabs (keep-alive, URL-synced via `src/lib/tabs.ts`), inspector (tabs in `src/components/shell/Inspector.tsx`; panels portal into its Properties and Provenance tabs through `src/components/shell/slots.tsx`; shown only for project, plan and model tabs), bottom panel (Issues | Jobs), status bar, mascot launcher. `/` is the public landing page (`src/app/page.tsx`); `/projects/:id`, `/new`, `/profile` are redirects in `next.config.ts` (`NEXT_PUBLIC_DEMO_ONLY=1`, the static demo host, redirects every account route to `/` and drops the API proxy); `/viewer?model=` is public (static files); `/viewer?share=` stays a standalone page around `ModelViewer`.
- One command registry (`src/lib/commands.ts`) feeds the menu bar, the palette, shortcuts and the mascot popover (no LLM). Add actions there, not in components. The mascot also answers canned questions (`src/lib/mascot-context.ts`) from the focused tab's Issues list and selected element (`useTabElement`); answers state only what those panels show.
- The old per-page nav (`AppNav`, `Breadcrumbs`) is gone: do not add page-level navigation to tab content.
- Menu bar is a real `role=menubar` (`src/components/shell/MenuBar.tsx`, `src/lib/menu-keys.ts`): Left/Right/Home/End between titles, Down/Enter/Space open, Up/Down inside a menu, Esc closes. Checkpoint e2e lives in `e2e/checkpoints.e2e.ts`.
