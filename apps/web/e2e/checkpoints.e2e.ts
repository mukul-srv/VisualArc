import { expect, test, type Page } from "@playwright/test";
import { expectNoA11yViolations } from "./a11y";
import { COMMANDS } from "../src/lib/commands";
import { createProject, menuItem, openFirstPlan } from "./helpers";

// Checkpoints 2 and 3 of the workspace shell, driven the way the user would (real browser, shell routes).
const EXPECT = { timeout: 30_000 };
const uid = () => `e2e-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;

/** Press Tab until the target is focused (keyboard-only reach), failing if it takes more than `max` presses. */
async function tabTo(page: Page, target: ReturnType<Page["locator"]>, key = "Tab", max = 40) {
  for (let i = 0; i < max; i++) {
    if (await target.evaluate((el) => el === document.activeElement).catch(() => false)) return;
    await page.keyboard.press(key);
  }
  await expect(target).toBeFocused(EXPECT);
}

test("checkpoint 2+3: panels follow the tab, jobs show while running, palette reaches every action, upload to edit to 3D to screenshot", async ({ page }) => {
  test.setTimeout(240_000);
  const name = uid();
  await createProject(page, name); // upload -> review -> create 3D model -> save as project
  const inspector = page.getByRole("complementary", { name: "Inspector" });
  await expectNoA11yViolations(page);

  // plan tab: edit, then a delayed save so the job is visible while it runs
  const tree = await openFirstPlan(page, name);
  const canvas = page.getByLabel("Editable plan");
  await expect(canvas).toBeVisible({ timeout: 60_000 });
  await page.getByRole("button", { name: "Add wall", exact: true }).click();
  await canvas.click({ position: { x: 60, y: 60 } });
  await canvas.click({ position: { x: 200, y: 60 } });
  await expect(inspector.getByText(/Select a wall, opening or room/)).toBeVisible(EXPECT);
  await menuItem(page, "View", "Toggle panel");
  await page.route("**/floors/*/edits", async (route) => {
    await new Promise((r) => setTimeout(r, 4_000));
    await route.continue();
  });
  await page.getByRole("button", { name: /^Save \(1 change\)/ }).click();
  const status = page.getByRole("contentinfo").getByRole("status");
  await expect(status).toContainText("Save plan edits", EXPECT);
  await page.getByRole("tab", { name: "Jobs" }).click();
  await expect(page.getByRole("list", { name: "Jobs" }).getByText(/^Save plan edits: /)).toBeVisible(EXPECT);
  await expect(status).toHaveText("Ready", EXPECT);
  await page.unroute("**/floors/*/edits");
  await page.getByRole("tab", { name: /^Issues/ }).click();
  await expect(page.getByRole("tab", { name: /^Issues \(\d+\)/ })).toBeVisible(EXPECT); // a lone wall blocks the save: issues for this tab
  await expectNoA11yViolations(page);

  // 3D tab: issues of the plan tab do not follow, the inspector swaps to the viewer panels
  await tree.getByRole("treeitem", { name: "3D model" }).first().click();
  await expect(page.getByRole("toolbar", { name: "Viewer tools" })).toBeVisible({ timeout: 60_000 });
  await expect(inspector.getByRole("button", { name: "Render / screenshot…" })).toBeVisible(EXPECT);
  await expect(inspector.getByText(/Select a wall, opening or room/)).toHaveCount(0);
  await expect(page.getByRole("tab", { name: /^Issues \(\d+\)/ })).toHaveCount(0);

  // every menu action is a palette entry (compared against the registry, nothing hardcoded)
  await page.getByRole("tab", { name: /\(plan\)/ }).click();
  await page.keyboard.press("Control+K");
  const palette = page.getByRole("dialog", { name: "Command palette" });
  const listed = COMMANDS.filter((c) => !["view.unpinTab", "view.closeSplit"].includes(c.id)); // unpinned plan tab between two others, no split: only these are disabled
  await expect(palette.getByRole("option")).toHaveCount(listed.length, EXPECT);
  for (const c of listed) await expect(palette.getByRole("option", { name: `${c.group}: ${c.title}` })).toBeVisible();
  await page.keyboard.press("Escape");
  const bar = page.getByRole("menubar", { name: "Menu" });
  for (const g of new Set(COMMANDS.map((c) => c.group))) {
    await bar.getByRole("menuitem", { name: g, exact: true }).click();
    for (const c of COMMANDS.filter((x) => x.group === g)) await expect(page.getByRole("menu", { name: g }).getByRole("menuitem", { name: new RegExp(`^${c.title.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}( Ctrl\+.*)?$`) })).toBeVisible(); // anchored: "Pin tab" is inside "Unpin tab"
    await page.keyboard.press("Escape");
  }

  // render dialog on the 3D tab: realtime screenshot, Esc closes
  await page.getByRole("tab", { name: /\(3D\)/ }).click();
  await inspector.getByRole("button", { name: "Render / screenshot…" }).click();
  const render = page.getByRole("dialog", { name: "Render" });
  await expect(render).toBeVisible(EXPECT);
  await render.getByRole("button", { name: /^Screenshot/ }).click();
  await expect(render.getByRole("img", { name: "Screenshot" })).toBeVisible({ timeout: 60_000 });
  await expectNoA11yViolations(page);
  await page.keyboard.press("Escape");
  await expect(render).toHaveCount(0);
});

test("keyboard only: menu bar, explorer, tabs, palette, mascot and a dialog", async ({ page }) => {
  await page.goto("/app");
  await expect(page.getByRole("tab", { name: "Welcome", selected: true })).toBeVisible(EXPECT);
  const bar = page.getByRole("menubar", { name: "Menu" });

  // menu bar: Tab in, open, choose with Enter
  await tabTo(page, bar.getByRole("menuitem", { name: "File", exact: true }));
  await page.keyboard.press("ArrowDown");
  const fileMenu = page.getByRole("menu", { name: "File" });
  await expect(fileMenu.getByRole("menuitem").first()).toBeFocused(); // visible is not enough: focus lands after it
  await page.keyboard.press("ArrowDown");
  await expect(page.getByRole("menuitem", { name: "Profile" })).toBeFocused();
  await page.keyboard.press("Enter"); // File > Profile
  await expect(page.getByRole("tab", { name: "Profile", selected: true })).toBeVisible(EXPECT);

  // explorer: Tab in, arrows and Enter
  const tree = page.getByRole("tree", { name: "Projects and models" });
  await tabTo(page, tree.getByRole("treeitem").first());
  await page.keyboard.press("ArrowLeft"); // collapse Projects
  await expect(tree.getByRole("treeitem", { name: "Projects" })).toHaveAttribute("aria-expanded", "false");
  await page.keyboard.press("ArrowRight");
  await expect(tree.getByRole("treeitem", { name: "Projects" })).toHaveAttribute("aria-expanded", "true");
  await page.keyboard.press("ArrowDown"); // a row stays the single tab stop after the tree changes
  await expect(tree.locator('[role="treeitem"][tabindex="0"]')).toHaveCount(1);

  // tabs: arrows move between them
  await page.getByRole("tab", { name: "Profile" }).focus();
  await page.keyboard.press("Home");
  await expect(page.getByRole("tab", { name: "Welcome", selected: true })).toBeVisible(EXPECT);

  // palette: Enter with an empty query runs nothing, typing then Enter runs; Esc returns focus
  await page.keyboard.press("Control+K");
  const palette = page.getByRole("dialog", { name: "Command palette" });
  await page.keyboard.press("Enter");
  await expect(palette).toBeVisible();
  await expect(page).toHaveURL(/\/app$/);
  await page.keyboard.type("toggle panel");
  await page.keyboard.press("Enter");
  await expect(palette).toHaveCount(0);
  await expect(page.getByRole("tab", { name: "Jobs" })).toBeVisible(EXPECT);
  await page.keyboard.press("Control+J");
  await expect(page.getByRole("tab", { name: "Jobs" })).toHaveCount(0);

  // mascot: Tab to it, Enter opens, type + Enter runs, Esc closes
  const mascot = page.getByRole("button", { name: "Mascot assistant" });
  await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
  await tabTo(page, mascot, "Shift+Tab"); // the launcher is the last stop in the page
  await page.keyboard.press("Enter");
  await page.keyboard.type("profile");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/app\/profile$/, EXPECT);
  await expect(mascot).toBeFocused();
  await page.keyboard.press("Enter");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog", { name: "Mascot assistant" })).toHaveCount(0);
  await expect(mascot).toBeFocused();

  await expectNoA11yViolations(page);
});

test("axe: shell states (welcome, panel open, palette, narrow drawers)", async ({ page }) => {
  await page.goto("/app");
  await expect(page.getByRole("tab", { name: "Welcome", selected: true })).toBeVisible(EXPECT);
  await expectNoA11yViolations(page);
  await menuItem(page, "View", "Toggle panel");
  await expect(page.getByRole("tab", { name: "Issues" })).toBeVisible(EXPECT);
  await expectNoA11yViolations(page);
  await page.keyboard.press("Control+K");
  await expectNoA11yViolations(page);
  await page.keyboard.press("Escape");
  await page.setViewportSize({ width: 800, height: 800 });
  const side = page.getByRole("button", { name: "Explorer", exact: true });
  if ((await side.getAttribute("aria-expanded")) !== "true") await side.click();
  await expectNoA11yViolations(page);
});
