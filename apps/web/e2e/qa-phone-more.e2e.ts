import { readFileSync } from "node:fs";
import { expect, test, type Locator, type Page } from "@playwright/test";
import { createProject, openDock, viewerReady } from "./helpers";

// Phone More menu at 390 px: every item opens and works on a saved project (furnish, measure, record, render, exports).
test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
const SLOW = { timeout: 90_000 };

async function moreMenu(page: Page) {
  const panel = await openDock(page, "More");
  const box = (await panel.boundingBox())!;
  expect(box.x).toBeGreaterThanOrEqual(0);
  expect(box.x + box.width).toBeLessThanOrEqual(390);
  return panel;
}

/** Click a More item, then fetch the More menu again (it may close after an item). */
async function inMore(page: Page, act: (m: Locator) => Promise<void>) {
  const m = await moreMenu(page);
  await act(m);
}

test("phone More menu at 390 px: every item opens and works", async ({ page }) => {
  test.setTimeout(480_000);
  await createProject(page, `qa-more-${Date.now()}`);
  await page.getByRole("button", { name: "Close inspector" }).click(); // createProject opens it; on a phone it covers the page
  await page.getByRole("button", { name: "View in 3D" }).click();
  await expect(viewerReady(page)).toBeVisible(SLOW);

  // Furnish (a More section on a phone): furnish the two unnamed rooms, then Furniture is pressed
  await inMore(page, async (m) => {
    await m.getByText(/^Furnish as/).click({ timeout: 60_000 });
    await m.getByLabel("Furnish Room 1 as").selectOption({ index: 1 });
    await m.getByLabel("Furnish Room 2 as").selectOption({ index: 2 });
    await expect(m.getByRole("button", { name: "Furniture", exact: true })).toHaveAttribute("aria-pressed", "true", { timeout: 60_000 });
  });

  // Measure: toggles on (pressed, hint shown) and off
  await inMore(page, async (m) => {
    const measure = m.getByRole("button", { name: "Measure", exact: true });
    await measure.click();
    await expect(measure).toHaveAttribute("aria-pressed", "true");
  });
  await expect(page.getByText("Tap point A, then point B")).toBeVisible();
  await inMore(page, async (m) => {
    const measure = m.getByRole("button", { name: "Measure", exact: true });
    await measure.click();
    await expect(measure).toHaveAttribute("aria-pressed", "false");
  });

  // Render / screenshot…: opens the render dialog, Escape closes it
  await inMore(page, async (m) => {
    await m.getByRole("button", { name: /^Render \/ screenshot/ }).click();
  });
  const render = page.getByRole("dialog", { name: "Render" });
  await expect(render).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(render).toBeHidden();

  // Record 20 s: starts (pressed, timer shown); a second press stops it
  await inMore(page, async (m) => {
    await m.getByRole("button", { name: /^Record 20 s/ }).click();
  });
  await inMore(page, async (m) => {
    await expect(m.getByRole("button", { name: /^Record 20 s/ })).toHaveAttribute("aria-pressed", "true");
  });
  await inMore(page, async (m) => {
    await m.getByRole("button", { name: /^Record 20 s/ }).click();
  });
  await inMore(page, async (m) => {
    await expect(m.getByRole("button", { name: /^Record 20 s/ })).toHaveAttribute("aria-pressed", "false", { timeout: 30_000 });
  });

  // Exports: each is a download with the right file
  const exp = async (label: string, ext: string) => {
    const m = await moreMenu(page);
    const [dl] = await Promise.all([page.waitForEvent("download", SLOW), m.getByRole(label.includes("GLB") ? "button" : "link", { name: label, exact: true }).click()]);
    expect(dl.suggestedFilename().toLowerCase()).toContain(ext);
    expect(await dl.failure()).toBeNull();
    return dl;
  };
  const obj = await exp("Export OBJ", ".obj");
  expect(readFileSync((await obj.path())!).toString("utf8")).toMatch(/^v /m);
  const ifc = await exp("Export IFC", ".ifc");
  expect(readFileSync((await ifc.path())!).toString("utf8", 0, 12)).toBe("ISO-10303-21");
  const glb = await exp("Export GLB", ".glb");
  expect(readFileSync((await glb.path())!).toString("latin1", 0, 4)).toBe("glTF");

  await page.keyboard.press("Escape");
  await expect(page.getByRole("toolbar", { name: "Viewer tools" })).toBeVisible();
});
