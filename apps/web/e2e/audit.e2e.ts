import fs from "node:fs";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { createProject, generateFixture } from "./helpers";

// Audit gaps not covered by the other specs: layout persistence, deep-tab reload, bad uploads, odd names,
// two-floor upload, history navigation, rapid tab churn, and a console/network sweep over a full flow.
const INPUT = path.resolve(__dirname, "../../../fixtures/input");
const uid = () => `audit-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;

function watch(page: Page) {
  const errors: string[] = [];
  const failed: string[] = [];
  page.on("console", (m) => {
    if (m.type() === "error") errors.push(m.text());
  });
  page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
  page.on("response", (r) => {
    if (r.status() >= 400 && !r.url().includes("/_next/")) failed.push(`${r.status()} ${r.url()}`);
  });
  return { errors, failed };
}

test("layout: keyboard-resized sidebar and panel persist after reload", async ({ page }) => {
  await page.goto("/app");
  const side = page.getByRole("separator", { name: "Resize sidebar" });
  await expect(side).toBeVisible();
  const before = Number(await side.getAttribute("aria-valuenow"));
  await side.focus();
  for (let i = 0; i < 4; i++) await page.keyboard.press("ArrowRight");
  const after = Number(await side.getAttribute("aria-valuenow"));
  expect(after).toBeGreaterThan(before);
  // mouse drag too
  const box = (await side.boundingBox())!;
  await page.mouse.move(box.x + box.width / 2, box.y + 200);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width / 2 + 60, box.y + 200, { steps: 5 });
  await page.mouse.up();
  const dragged = Number(await side.getAttribute("aria-valuenow"));
  expect(dragged).toBeGreaterThan(after);
  await page.reload();
  await expect(page.getByRole("separator", { name: "Resize sidebar" })).toHaveAttribute("aria-valuenow", String(dragged));
});

test("deep tab URL reload keeps the active tab; back/forward walk the tab history", async ({ page }) => {
  test.setTimeout(180_000);
  const { errors, failed } = watch(page);
  const name = uid();
  await createProject(page, name);
  const tree = page.getByRole("tree", { name: "Projects and models" });
  await tree.getByRole("treeitem", { name }).click();
  await tree.getByRole("treeitem", { level: 3, expanded: false }).first().click();
  await tree.getByRole("treeitem", { name: "3D model" }).click();
  await expect(page).toHaveURL(/\/model/, { timeout: 60_000 });
  const deep = page.url();
  expect(errors, errors.join("\n")).toEqual([]); // everything before the reload counts
  expect(failed, failed.join("\n")).toEqual([]);
  await page.reload();
  await expect(page).toHaveURL(deep);
  await expect(page.getByRole("tab", { name: /\(3D\)/, selected: true })).toBeVisible({ timeout: 60_000 });
  await expect(page.getByRole("toolbar", { name: "Viewer tools" })).toBeVisible({ timeout: 60_000 });
  // the reload cuts the old page's in-flight requests (the dev proxy logs them as 500 "socket hang up"): only count problems after it settles
  errors.length = 0;
  failed.length = 0;
  // history: Welcome -> deep tab, back returns, forward returns again
  await page.getByRole("tab", { name: "Welcome" }).click();
  await expect(page).toHaveURL(/\/app$/);
  await page.goBack();
  await expect(page).toHaveURL(deep);
  await expect(page.getByRole("tab", { name: /\(3D\)/, selected: true })).toBeVisible();
  await page.goForward();
  await expect(page).toHaveURL(/\/app$/);
  expect(errors, errors.join("\n")).toEqual([]);
  expect(failed, failed.join("\n")).toEqual([]);
});

test("rapid tab churn: open and close many tabs, no crash, tab strip stays usable", async ({ page }) => {
  await page.goto("/app");
  await expect(page.getByRole("tab", { name: "Welcome" })).toBeVisible(); // keys pressed before the shell hydrates are lost
  const pageErrors: string[] = [];
  page.on("pageerror", (e) => pageErrors.push(e.message));
  for (let i = 0; i < 5; i++) {
    await page.keyboard.press("Control+K");
    await page.keyboard.type("new project");
    await page.keyboard.press("Enter");
    await page.keyboard.press("Control+K");
    await page.keyboard.type("profile");
    await page.keyboard.press("Enter");
  }
  const tabs = page.getByRole("tab");
  const n = await tabs.count();
  expect(n).toBeLessThanOrEqual(4); // opening an already-open tab must focus it, not duplicate it
  const close = page.getByRole("button", { name: /^Close Profile/ });
  await expect(close).toHaveCount(1);
  await close.dblclick(); // double-click must not throw
  await expect(page.getByRole("tab", { name: "Welcome" })).toBeVisible();
  expect(pageErrors, pageErrors.join("\n")).toEqual([]);
});

test("many open tabs: one row, each close button right after its tab", async ({ page }) => {
  await page.goto("/app");
  await expect(page.getByRole("tab", { name: "Welcome", selected: true })).toBeVisible({ timeout: 30_000 }); // hydrated before keys
  for (const q of ["new project", "profile"]) {
    await page.keyboard.press("Control+K");
    await page.keyboard.type(q);
    await page.keyboard.press("Enter");
  }
  await expect(page.getByRole("tab", { name: "Profile", selected: true })).toBeVisible({ timeout: 30_000 });
  // a new tab slides in (tab-in, 6px): measure only once the finite animations are done
  await page.evaluate(() => Promise.all(document.getAnimations().filter((a) => a.effect?.getComputedTiming().iterations !== Infinity).map((a) => a.finished.catch(() => {}))));
  const tabs = page.getByRole("tab");
  const n = await tabs.count();
  expect(n).toBeGreaterThanOrEqual(2);
  const ys = new Set<number>();
  for (let i = 0; i < n; i++) {
    const t = (await tabs.nth(i).boundingBox())!;
    ys.add(Math.round(t.y));
    const label = ((await tabs.nth(i).textContent()) ?? "").trim();
    const c = (await page.getByRole("button", { name: `Close ${label}`, exact: true }).boundingBox())!;
    expect(c.x).toBeGreaterThanOrEqual(t.x); // the × sits inside its own tab's right edge
    expect(c.x + c.width).toBeLessThanOrEqual(t.x + t.width + 1);
    expect(Math.abs(c.y - t.y)).toBeLessThan(4);
  }
  expect(ys.size).toBe(1); // one row, not wrapped
});

test("bad uploads give plain text, never a crash", async ({ page }) => {
  const { errors } = watch(page);
  const bad = [
    { name: "empty.dxf", mimeType: "application/dxf", buffer: Buffer.alloc(0) },
    { name: "fake.dxf", mimeType: "application/dxf", buffer: Buffer.from("this is not a dxf file at all") },
  ];
  for (const f of bad) {
    await page.goto("/new");
    await page.getByLabel("Floor plan file").setInputFiles(f);
    // the file is rejected on pick, before "Check my plan" is needed
    const msg = page.getByText(/rejected|could not|not a valid|cannot|can't/i).first();
    await expect(msg).toBeVisible({ timeout: 60_000 });
    const text = (await msg.textContent()) ?? "";
    expect(text).not.toMatch(/Traceback|at .*\.py|\bundefined\b|\[object Object\]/);
    expect(text.length).toBeGreaterThan(5);
  }
  // PDF: inspected, never silently converted
  await page.goto("/new");
  await page.getByLabel("Floor plan file").setInputFiles(path.join(INPUT, "fixture_plan.pdf"));
  await expect(page.getByRole("heading", { name: "PDF scale" })).toBeVisible({ timeout: 60_000 });
  await expect(page.getByLabel("I confirm this scale is correct")).not.toBeChecked(); // never pre-confirmed
  await expect(page.getByRole("heading", { name: "Review before saving" })).toHaveCount(0); // needs confirmation first
  expect(errors.filter((e) => /pageerror/.test(e))).toEqual([]);
});

test("two-story house: the units override is offered and opens the review", async ({ page }) => {
  test.skip(!fs.existsSync(path.join(INPUT, "Two-story-house-410202.dxf")), "licensed fixture is not in the repo");
  test.setTimeout(180_000);
  await page.goto("/new");
  await page.getByLabel("Floor plan file").setInputFiles(path.join(INPUT, "Two-story-house-410202.dxf"));
  await page.getByRole("button", { name: "Check my plan", exact: true }).click();
  // header says inches but it is drawn in metres: the UI must offer the unit override
  const units = page.getByRole("combobox", { name: /unit/i });
  await expect(units).toBeVisible({ timeout: 90_000 });
  await units.selectOption("m");
  // choosing a unit re-checks the plan and opens the review by itself
  await expect(page.getByRole("heading", { name: "Review before saving" })).toBeVisible({ timeout: 90_000 });
});

test("odd project names: 200 chars and emoji keep the shell layout intact", async ({ page }) => {
  test.setTimeout(180_000);
  const long = "L".repeat(200);
  const emoji = `🏠 plan ${Date.now() % 1000} ✅`;
  for (const name of [long, emoji]) {
    await createProject(page, name);
    await page.goto("/app");
    const doc = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth }));
    expect(doc.sw).toBeLessThanOrEqual(doc.cw + 1); // no page-wide horizontal overflow
    const tree = page.getByRole("tree", { name: "Projects and models" });
    const item = tree.getByRole("treeitem", { name: name.slice(0, 20) }).first();
    await expect(item).toBeVisible();
    const b = await item.boundingBox();
    expect(b!.x + b!.width).toBeLessThanOrEqual((await page.getByRole("complementary", { name: "Explorer" }).boundingBox())!.x + (await page.getByRole("complementary", { name: "Explorer" }).boundingBox())!.width + 1); // the row stays inside the sidebar
  }
});

test("console and network sweep: full upload, plan, 3D, panels, palette produce no errors", async ({ page }) => {
  test.setTimeout(180_000);
  const { errors, failed } = watch(page);
  await generateFixture(page);
  await expect(page.getByRole("toolbar", { name: "Viewer tools" })).toBeVisible({ timeout: 60_000 });
  await page.keyboard.press("Control+J");
  await page.keyboard.press("Control+K");
  await page.keyboard.press("Escape");
  await page.keyboard.press("Control+Alt+B");
  await page.keyboard.press("Control+Alt+B");
  await page.keyboard.press("Control+J");
  await page.goto("/app");
  await expect(page.getByRole("tab", { name: "Welcome" })).toBeVisible();
  expect(errors, errors.join("\n")).toEqual([]);
  expect(failed, failed.join("\n")).toEqual([]);
});

test("share link opens logged out with no shell and no edit controls", async ({ page, browser }) => {
  test.setTimeout(180_000);
  const name = uid();
  const pid = await createProject(page, name);
  await page.goto(`/app/projects/${pid}`);
  await page.getByRole("button", { name: "Share", exact: true }).click();
  // create the link through the Sharing UI
  await page.getByRole("button", { name: "Create read-only link" }).click();
  const link = page.getByLabel("Share link");
  await expect(link).toBeVisible({ timeout: 30_000 });
  const href = await link.inputValue();
  const ctx = await browser.newContext({ storageState: { cookies: [], origins: [] } });
  const anon = await ctx.newPage();
  await anon.goto(new URL(href, page.url()).toString());
  await expect(anon.getByText(/Shared view/i)).toBeVisible({ timeout: 60_000 });
  await expect(anon.getByRole("menubar")).toHaveCount(0);
  await expect(anon.getByRole("button", { name: /Add wall|Save/ })).toHaveCount(0);
  await ctx.close();
});
