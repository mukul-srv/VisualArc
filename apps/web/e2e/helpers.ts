import path from "node:path";
import { expect, type Page } from "@playwright/test";

const FIXTURE = path.resolve(__dirname, "../../../fixtures/input/fixture_a.dxf");

/** Upload fixture_a.dxf through the UI and land in its model tab (a standalone generation); returns the generation id. */
export async function generateFixture(page: Page) {
  await page.goto("/new");
  await page.getByLabel("Floor plan file").setInputFiles(FIXTURE);
  await page.getByRole("button", { name: "Check my plan", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Review before saving" })).toBeVisible({ timeout: 90_000 });
  await page.getByRole("button", { name: "Create 3D model" }).click();
  await expect(page).toHaveURL(/\/app\/models\//, { timeout: 90_000 });
  return page.url().split("/app/models/")[1].split(/[?#]/)[0];
}

/** Generate, then save that model (not just the newest: parallel tests share the account) as a uniquely named project; returns its id. */
export async function createProject(page: Page, name: string) {
  const gid = await generateFixture(page);
  await page.goto("/");
  const mine = page.getByRole("list", { name: "Unsaved models" }).getByRole("listitem").filter({ has: page.locator(`a[href$="/app/models/${gid}"]`) });
  await mine.getByRole("button", { name: "Save as project" }).click();
  await page.getByLabel("Project name").fill(name);
  await page.getByRole("button", { name: "Create project" }).click();
  await expect(page).toHaveURL(/\/projects\/[^/]+$/, { timeout: 30_000 }); // the first visit compiles the route in dev
  return page.url().split("/projects/")[1].split(/[?#]/)[0];
}

/** Pick a menu command through the menu bar (mouse). The menu closes after the click. */
export async function menuItem(page: Page, group: string, item: string) {
  const bar = page.getByRole("menubar", { name: "Menu" });
  await bar.getByRole("menuitem", { name: group, exact: true }).click();
  // anchored ("Pin tab" is inside "Unpin tab"), allowing the shortcut hint some items carry
  const title = item.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  await page.getByRole("menu", { name: group }).getByRole("menuitem", { name: new RegExp(`^${title}( Ctrl\\+.*)?$`) }).click();
}

/** Expand the project in the Explorer and open its first floor's 2D plan (first floor row: the project may have several). */
export async function openFirstPlan(page: Page, projectName: string) {
  const tree = page.getByRole("tree", { name: "Projects and models" });
  await tree.getByRole("treeitem", { name: projectName }).click();
  await tree.getByRole("treeitem", { level: 3, expanded: false }).first().click();
  await tree.getByRole("treeitem", { name: "2D plan" }).first().click();
  return tree;
}
