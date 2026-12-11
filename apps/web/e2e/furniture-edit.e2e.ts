import { expect, test, type Page } from "@playwright/test";
import { createProject, openDock, viewerReady } from "./helpers";

// Furniture editing in the 3D view: select a piece, change it, reload (the edit survives), and a bake made before the
// edit is no longer offered. Pieces are found by scanning the view, never by fixture coordinates.
const bar = (page: Page) => page.getByRole("toolbar", { name: "Edit furniture" });

async function selectAPiece(page: Page) {
  const view = page.locator("canvas").first();
  const box = (await view.boundingBox())!;
  for (let y = 0.2; y < 0.75; y += 0.05)
    for (let x = 0.2; x < 0.8; x += 0.05) {
      await page.mouse.click(box.x + box.width * x, box.y + box.height * y);
      if (await bar(page).getByRole("button", { name: "Delete piece" }).isVisible()) return;
    }
  throw new Error("no piece found in the view");
}

test("furniture: edit a piece, reload, the edit survives and an earlier bake is stale", async ({ page }) => {
  test.setTimeout(600_000);
  const pid = await createProject(page, `furn-${Date.now()}`, "fixture_openings.dxf");
  await page.getByRole("button", { name: "View in 3D" }).click();
  await expect(viewerReady(page)).toBeVisible({ timeout: 90_000 });

  // the fixture's rooms are unnamed, so the user says what each is
  const furnish = await openDock(page, "Furnish");
  await furnish.getByText(/^Furnish as/).click({ timeout: 60_000 });
  await furnish.getByLabel("Furnish Room 1 as").selectOption({ index: 1 });
  await furnish.getByLabel("Furnish Room 2 as").selectOption({ index: 2 });
  await expect(furnish.getByRole("button", { name: "Furniture", exact: true })).toHaveAttribute("aria-pressed", "true", { timeout: 60_000 });
  await page.getByRole("toolbar", { name: "Viewer tools" }).getByRole("button", { name: "Furnish", exact: true }).click();
  const view = await openDock(page, "View");
  await view.getByRole("button", { name: "Top-down" }).click();
  await page.getByRole("toolbar", { name: "Viewer tools" }).getByRole("button", { name: "View", exact: true }).click();

  // a bake of the furnished rooms
  const scene = await openDock(page, "Scene");
  await scene.getByRole("button", { name: "Bake lighting" }).click({ timeout: 60_000 });
  await openDock(page, "Scene");
  await expect(scene.getByRole("combobox", { name: /^Light/ })).toBeVisible({ timeout: 480_000 });
  await page.getByRole("toolbar", { name: "Viewer tools" }).getByRole("button", { name: "Scene", exact: true }).click();

  // select a piece and delete it: saved, and the bake no longer fits the scene
  await selectAPiece(page);
  await bar(page).getByRole("button", { name: "Turn left 90 degrees" }).click();
  await expect(bar(page).getByRole("button", { name: "Undo furniture edit" })).toBeEnabled();
  await bar(page).getByRole("button", { name: "Delete piece" }).click();
  await expect.poll(async () => {
    const m = await (await page.request.get(`/api/v1/projects/${pid}`)).json();
    return Object.values<unknown[]>(m.furniture ?? {}).flat().map((o) => (o as { op: string }).op);
  }, { timeout: 30_000 }).toEqual(["move", "delete"]);
  const stale = await openDock(page, "Scene");
  await expect(stale.getByRole("button", { name: "Bake lighting" })).toBeVisible({ timeout: 60_000 });
  await expect(stale.getByRole("combobox", { name: /^Light/ })).toHaveCount(0);
  await page.getByRole("toolbar", { name: "Viewer tools" }).getByRole("button", { name: "Scene", exact: true }).click();

  // reload: the edits come back from the project, and undo reaches them
  await page.reload();
  await expect(viewerReady(page)).toBeVisible({ timeout: 90_000 });
  const again = await openDock(page, "View");
  await again.getByRole("button", { name: "Top-down" }).click();
  await page.getByRole("toolbar", { name: "Viewer tools" }).getByRole("button", { name: "View", exact: true }).click();
  await selectAPiece(page);
  await expect(bar(page).getByRole("button", { name: "Undo furniture edit" })).toBeEnabled();

  // a phone's width: the bar stays inside the screen and clear of the dock
  await page.setViewportSize({ width: 400, height: 800 });
  await selectAPiece(page);
  const b = (await bar(page).boundingBox())!;
  const dock = (await page.getByRole("toolbar", { name: "Viewer tools" }).boundingBox())!;
  expect(b.x).toBeGreaterThanOrEqual(0);
  expect(b.x + b.width).toBeLessThanOrEqual(400);
  expect(b.y + b.height).toBeLessThanOrEqual(dock.y + 1);
  // job toasts are lifted by the whole dock, edit bar included
  const clear = await page.evaluate(() => parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--dock-clear")));
  expect(clear).toBeGreaterThanOrEqual(b.height + dock.height);
});
