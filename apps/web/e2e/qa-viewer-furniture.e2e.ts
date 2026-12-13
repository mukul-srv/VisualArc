import { expect, test } from "@playwright/test";
import { furnitureBar as bar, openDock, selectAPiece } from "./helpers";
import { closeDock, differsFrom, furnish, manifest, openProject3d, settled, topDown } from "./qa-viewer-helpers";

const ops = async (page: import("@playwright/test").Page, pid: string) =>
  Object.values<unknown[]>((await manifest(page, pid)).furniture ?? {}).flat().map((o) => (o as { op: string }).op);

test("Style: another palette repaints the staged rooms", async ({ page }) => {
  test.setTimeout(300_000);
  await openProject3d(page, `qa-style-${Date.now()}`, "fixture_openings.dxf");
  await furnish(page);
  await topDown(page);
  const panel = await openDock(page, "Furnish");
  const style = panel.getByLabel("Style");
  const first = await style.inputValue();
  const others = await style.locator("option").evaluateAll((o) => o.map((x) => (x as HTMLOptionElement).value));
  expect(others.length).toBeGreaterThan(1);
  await closeDock(page, "Furnish");
  const before = await settled(page);
  const next = others.find((v) => v !== first)!;
  await (await openDock(page, "Furnish")).getByLabel("Style").selectOption(next);
  await expect(panel.getByLabel("Style")).toHaveValue(next);
  await closeDock(page, "Furnish");
  await differsFrom(page, before);
});

test("Reset room: undoes every edit in the room and brings back the default pieces", async ({ page }) => {
  test.setTimeout(300_000);
  const pid = await openProject3d(page, `qa-reset-${Date.now()}`, "fixture_openings.dxf");
  await furnish(page);
  await topDown(page);
  const pristine = await settled(page);

  await selectAPiece(page);
  await bar(page).getByRole("button", { name: "Turn left 90 degrees" }).click();
  await expect.poll(() => ops(page, pid), { timeout: 30_000 }).toEqual(["move"]);
  await page.keyboard.press("Escape");
  await differsFrom(page, pristine); // the piece is turned in the view
  const turned = await settled(page);

  // the same piece again, so the same room: reset it from the edit bar
  await selectAPiece(page);
  await bar(page).getByRole("button", { name: "Reset room" }).click();
  await expect.poll(() => ops(page, pid), { timeout: 30_000 }).toEqual([]);
  await page.keyboard.press("Escape");
  await differsFrom(page, turned); // the piece is back in the view
});
