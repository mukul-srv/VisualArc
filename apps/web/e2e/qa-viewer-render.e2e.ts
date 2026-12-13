import { readFileSync } from "node:fs";
import { expect, test } from "@playwright/test";
import { openDock } from "./helpers";
import { openProject3d } from "./qa-viewer-helpers";

// Its own file and browser, as render-drop: path tracing on a software GPU can leave the GPU process busy.
test.use({ launchOptions: { args: ["--js-flags=--expose-gc"] } });

test("render: a path-traced still finishes and downloads as a PNG", async ({ page }) => {
  test.setTimeout(420_000);
  await openProject3d(page, `qa-render-${Date.now()}`);
  await (await openDock(page, "Tools")).getByRole("button", { name: "Render / screenshot…" }).click();
  const dialog = page.getByRole("dialog", { name: "Render" });
  await expect(dialog).toBeVisible();
  await dialog.getByLabel("Target samples").fill("1"); // the lowest the dialog allows
  // a software GPU starves the page on back-to-back samples, so space the frames out
  await page.evaluate(() => {
    const frame = window.requestAnimationFrame.bind(window);
    window.requestAnimationFrame = (cb) => window.setTimeout(() => frame(cb), 1000);
  });
  await dialog.getByRole("button", { name: "Start render" }).click();
  const link = dialog.getByRole("link", { name: /^Download PNG/ });
  await expect(link).toBeVisible({ timeout: 360_000 });
  await expect(dialog.getByRole("img", { name: "Path-traced still" })).toBeVisible();
  const [dl] = await Promise.all([page.waitForEvent("download"), link.click()]);
  expect(dl.suggestedFilename()).toMatch(/\.png$/);
  const png = readFileSync((await dl.path())!);
  expect(png.length).toBeGreaterThan(1000);
  expect(png.subarray(1, 4).toString("latin1")).toBe("PNG");
});
