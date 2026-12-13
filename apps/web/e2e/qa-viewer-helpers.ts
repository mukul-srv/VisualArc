import { expect, type Page } from "@playwright/test";
import { createProject, openDock, viewerReady } from "./helpers";

export const SLOW = { timeout: 90_000 };
export const dockBar = (page: Page) => page.getByRole("toolbar", { name: "Viewer tools" });
export const closeDock = (page: Page, menu: string) => dockBar(page).getByRole("button", { name: menu, exact: true }).click();

/** A saved project opened in its 3D view. */
export async function openProject3d(page: Page, name: string, file?: string) {
  const pid = await createProject(page, name, file);
  await page.getByRole("button", { name: "View in 3D" }).click();
  await expect(viewerReady(page)).toBeVisible(SLOW);
  return pid;
}

/** The project's manifest as the API holds it. */
export const manifest = async (page: Page, pid: string) => (await page.request.get(`/api/v1/projects/${pid}`)).json();

/** Furnish two unnamed rooms, as the user would, and look from above. */
export async function furnish(page: Page) {
  const panel = await openDock(page, "Furnish");
  await panel.getByText(/^Furnish as/).click({ timeout: 60_000 });
  await panel.getByLabel("Furnish Room 1 as").selectOption({ index: 1 });
  await panel.getByLabel("Furnish Room 2 as").selectOption({ index: 2 });
  await expect(panel.getByRole("button", { name: "Furniture", exact: true })).toHaveAttribute("aria-pressed", "true", { timeout: 60_000 });
  await closeDock(page, "Furnish");
}

export async function topDown(page: Page) {
  const view = await openDock(page, "View");
  await view.getByRole("button", { name: "Top-down" }).click();
  await closeDock(page, "View");
}

/** A picture of the 3D canvas. */
export const shot = (page: Page) => page.locator("canvas").first().screenshot();
/** The canvas stops changing (nothing animates), then returns its picture. */
export async function settled(page: Page) {
  let last = await shot(page);
  await expect.poll(async () => { const n = await shot(page); const same = n.equals(last); last = n; return same; }, { timeout: 30_000, intervals: [500] }).toBe(true);
  return last;
}
export const differsFrom = (page: Page, before: Buffer) => expect.poll(async () => (await shot(page)).equals(before), { timeout: 20_000 }).toBe(false);
