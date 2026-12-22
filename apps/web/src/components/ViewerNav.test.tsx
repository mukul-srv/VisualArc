import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import { ViewerNav } from "./ViewerNav";

const m = { id: "p1", name: "House" };
const html = (shared: boolean | null, manifest: typeof m | null, viewing: number | null = null) =>
  renderToStaticMarkup(<ViewerNav shared={shared} manifest={manifest} viewing={viewing} />);

test("until the share state is known nothing account-related renders (server render, first frame)", () => {
  for (const manifest of [m, null]) expect(html(null, manifest)).toBe("");
});

test("share-link visitors get only the read-only label, never account links", () => {
  const h = html(true, m);
  expect(h).toContain("Shared view (read-only): House");
  expect(h).not.toMatch(/href=|Back to|Dashboard/);
  expect(html(true, null)).toBe("");
});

test("signed-in project view renders no navigation of its own", () => {
  expect(html(false, m)).not.toMatch(/href=|Dashboard|Profile|Breadcrumb/);
});

test("past version: read-only banner", () => {
  expect(html(false, m, 3)).toContain("Viewing version 3 (read-only)");
});

test("standalone model: one Save as project action, a button in the shell else a dashboard link, never on share links", () => {
  const h = renderToStaticMarkup(<ViewerNav shared={false} manifest={null} viewing={null} standalone />);
  expect(h).toContain('role="note"');
  expect(h).toContain('href="/app#unsaved"');
  expect(h).not.toContain("Profile");
  const b = renderToStaticMarkup(<ViewerNav shared={false} manifest={null} viewing={null} standalone onSave={() => {}} />);
  expect(b).toMatch(/<button[^>]*>Save as project<\/button>/);
  expect(b).not.toContain("href=");
  expect(renderToStaticMarkup(<ViewerNav shared manifest={null} viewing={null} standalone />)).toBe("");
});

test("the drawing check stands beside the name, on a share link too", () => {
  const check = { status: "to_check", open: 2, confirmed: 1 } as const;
  const nav = (shared: boolean, manifest: typeof m | null, standalone = false) => renderToStaticMarkup(<ViewerNav shared={shared} manifest={manifest} viewing={null} check={check} standalone={standalone} />);
  expect(nav(true, m)).toMatch(/2 to check.*confirmed by hand/);
  expect(nav(false, m)).toMatch(/2 to check.*confirmed by you/);
  expect(nav(false, null, true)).toContain("2 to check");
});
