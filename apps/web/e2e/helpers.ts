import path from "node:path";
import { expect, type CDPSession, type Page } from "@playwright/test";
import { COMMANDS, keyHint } from "../src/lib/commands";

/** Per-run test accounts: a fresh owner and viewer each run, so the shared scratch DB does not pile up one user's projects. */
export const e2eEmail = (role: string) => `${role}-${process.env.E2E_RUN}@e2e.test`;

const input = (file: string) => path.resolve(__dirname, "../../../fixtures/input", file);

/** Upload a fixture (fixture_a.dxf unless named) through the UI and land in its model tab (a standalone generation); returns the generation id. */
export async function generateFixture(page: Page, file = "fixture_a.dxf") {
  await page.goto("/new");
  await page.getByLabel("Floor plan file").setInputFiles(input(file));
  await page.getByRole("button", { name: "Check my plan", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Review before saving" })).toBeVisible({ timeout: 90_000 });
  await page.getByRole("button", { name: "Create 3D model" }).click();
  await expect(page).toHaveURL(/\/app\/models\//, { timeout: 90_000 });
  return page.url().split("/app/models/")[1].split(/[?#]/)[0];
}

/** Generate, then save that model (not just the newest: parallel tests share the account) as a uniquely named project; returns its id. */
export async function createProject(page: Page, name: string, file?: string) {
  const gid = await generateFixture(page, file);
  await page.goto("/app");
  const mine = page.getByRole("list", { name: "Unsaved models" }).getByRole("listitem").filter({ has: page.locator(`a[href$="/app/models/${gid}"]`) });
  await mine.getByRole("button", { name: "Save as project" }).click();
  await page.getByLabel("Project name").fill(name);
  await page.getByRole("button", { name: "Create project" }).click();
  await expect(page).toHaveURL(/\/projects\/[^/]+$/, { timeout: 30_000 }); // the first visit compiles the route in dev
  await openInspector(page);
  return page.url().split("/projects/")[1].split(/[?#]/)[0];
}

/** The tab of an unsaved model. Found by id: its name changes from `Model <id>` to the file name once that loads. */
export const modelTab = (page: Page, gid: string) => page.locator(`[id="tab-model:gen:${gid}"]`);

/** A project page starts with its inspector collapsed (nothing to inspect yet); open it. */
export async function openInspector(page: Page) {
  const toggle = page.getByRole("button", { name: "Inspector", exact: true });
  await expect(toggle).toBeVisible();
  if ((await toggle.getAttribute("aria-expanded")) === "false") await toggle.click();
  await expect(toggle).toHaveAttribute("aria-expanded", "true");
}

/** Pick a menu command through the menu bar (mouse). The menu closes after the click. */
export async function menuItem(page: Page, group: string, item: string) {
  const bar = page.getByRole("menubar", { name: "Menu" });
  await bar.getByRole("menuitem", { name: group, exact: true }).click();
  // exact, so "Pin tab" is not "Unpin tab"; an item with a shortcut has its hint in the accessible name
  const binding = COMMANDS.find((c) => c.title === item)?.keybinding;
  const name = binding ? `${item} ${keyHint(binding)}` : item;
  await page.getByRole("menu", { name: group }).getByRole("menuitem", { name, exact: true }).click();
}

/** Expand the project in the Explorer and open its first floor's 2D plan (first floor row: the project may have several). */
export async function openFirstPlan(page: Page, projectName: string) {
  const tree = page.getByRole("tree", { name: "Projects and models" });
  await tree.getByRole("treeitem", { name: projectName }).click();
  await tree.getByRole("treeitem", { level: 3, expanded: false }).first().click();
  await tree.getByRole("treeitem", { name: "2D plan" }).first().click();
  return tree;
}

/** Click across the plan canvas until `found` is true (no fixture coordinates). */
export async function clickUntil(page: Page, found: () => Promise<boolean>) {
  const canvas = page.getByLabel("Editable plan");
  await expect(canvas).toBeVisible({ timeout: 60_000 });
  const box = (await canvas.boundingBox())!;
  for (let y = 0.2; y < 0.9; y += 0.1)
    for (let x = 0.2; x < 0.9; x += 0.1) {
      await canvas.click({ position: { x: box.width * x, y: box.height * y } });
      if (await found()) return;
    }
  throw new Error("nothing on the canvas matched");
}

/** The viewer has loaded its model: the info button (next to the name) only exists then. */
export const viewerReady = (page: Page) => page.getByRole("button", { name: "Model info" });

/** Open one of the viewer dock's menus (View, Furnish, Scene, Tools; on a phone also More) and return it. */
export async function openDock(page: Page, menu: string) {
  const bar = page.getByRole("toolbar", { name: "Viewer tools" });
  const panel = bar.getByRole("group", { name: menu, exact: true });
  if (!(await panel.isVisible())) await bar.getByRole("button", { name: menu, exact: true }).click();
  await expect(panel).toBeVisible();
  return panel;
}

type Point = { x: number; y: number; id: number };
export const touch = (cdp: CDPSession, type: "touchStart" | "touchMove" | "touchEnd" | "touchCancel", touchPoints: Point[]) =>
  cdp.send("Input.dispatchTouchEvent", { type, touchPoints });

/** The middle band of the screen, clear of the controls: what the walker sees. */
const view = (page: Page) => {
  const { width, height } = page.viewportSize()!;
  return page.screenshot({ clip: { x: width * 0.3, y: height * 0.45, width: width * 0.4, height: height * 0.2 } });
};
export const changed = async (page: Page, from: Buffer) => expect.poll(async () => (await view(page)).equals(from), { timeout: 20_000 }).toBe(false);
/** Waits until two frames in a row are the same: nothing is moving. */
export async function still(page: Page) {
  let last = await view(page);
  await expect
    .poll(async () => {
      const now = await view(page);
      const same = now.equals(last);
      last = now;
      return same;
    }, { timeout: 30_000, intervals: [500] })
    .toBe(true);
  return last;
}

export const furnitureBar = (page: Page) => page.getByRole("toolbar", { name: "Edit furniture" });

/** Click across the 3D view until a piece is selected that `wanted` accepts (no fixture coordinates); returns the page point. */
export async function selectAPiece(page: Page, wanted: () => Promise<boolean> = async () => true) {
  const inside = page.getByRole("button", { name: "Inside", exact: true }); // the roof comes off first
  if ((await inside.count()) && (await inside.getAttribute("aria-pressed")) !== "true") await inside.click();
  const box = (await page.locator("canvas").first().boundingBox())!;
  for (let y = 0.2; y < 0.75; y += 0.05)
    for (let x = 0.2; x < 0.8; x += 0.05) {
      const at = { x: box.x + box.width * x, y: box.y + box.height * y };
      await page.mouse.click(at.x, at.y);
      if ((await furnitureBar(page).getByRole("button", { name: "Delete piece" }).isVisible()) && (await wanted())) return at;
    }
  throw new Error("no such piece found in the view");
}
