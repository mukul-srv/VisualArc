import path from "node:path";
import { expect, test, type Page } from "@playwright/test";

// A sheet drawing with no stated scale: what was worked out shows in one line, and the scale is changed in place.
const detected = (page: Page) => page.getByRole("status", { name: "Detected" });

async function setScale(page: Page, ratio: string) {
  const dialog = page.getByRole("dialog", { name: "Drawing scale" });
  await dialog.getByLabel("Scale ratio N of 1:N").fill(ratio);
  await dialog.getByRole("button", { name: "Apply" }).click();
  await expect(dialog).toBeHidden({ timeout: 90_000 });
}

test("upload, detected chip, change the scale before and after the build", async ({ page }) => {
  await page.goto("/new");
  await page.getByLabel("Floor plan file").setInputFiles(path.resolve(__dirname, "../../../fixtures/input/fixture_sheet.dxf"));
  await expect(detected(page)).toHaveText("Detected: 1 floor · scale 1:96", { timeout: 90_000 });

  await page.getByRole("button", { name: "Change scale" }).click();
  await setScale(page, "100");
  await expect(detected(page)).toHaveText("Detected: 1 floor · scale 1:100", { timeout: 30_000 });

  await page.getByRole("button", { name: "Check my plan", exact: true }).click();
  const review = page.getByRole("region", { name: "Review", exact: true });
  await expect(review.getByRole("status", { name: "Detected" })).toHaveText(/1 floor · scale 1:100 · \d+ walls/, { timeout: 90_000 });
  await page.getByRole("button", { name: "Create 3D model" }).click();
  await expect(page).toHaveURL(/\/app\/models\//, { timeout: 90_000 });
  const gid = page.url().split("/app/models/")[1].split(/[?#]/)[0];

  await page.goto("/app");
  const mine = page.getByRole("list", { name: "Unsaved models" }).getByRole("listitem").filter({ has: page.locator(`a[href$="/app/models/${gid}"]`) });
  await mine.getByRole("button", { name: "Save as project" }).click();
  await page.getByLabel("Project name").fill(`Sheet ${Date.now()}`);
  await page.getByRole("button", { name: "Create project" }).click();
  await expect(detected(page)).toHaveText(/1 floor · scale 1:100 · \d+ walls/, { timeout: 60_000 });

  // two points on the plan work at phone width too
  await page.setViewportSize({ width: 400, height: 800 });
  await page.getByRole("button", { name: "Change scale" }).click();
  const dialog = page.getByRole("dialog", { name: "Drawing scale" });
  await dialog.getByLabel("Measure a known length").check();
  const canvas = dialog.getByLabel("Plan to measure on: click two points");
  await expect(canvas).toBeVisible({ timeout: 60_000 });
  const box = (await canvas.boundingBox())!;
  expect(box.x + box.width).toBeLessThanOrEqual(400);
  await canvas.click({ position: { x: box.width * 0.2, y: box.height / 2 } });
  await canvas.click({ position: { x: box.width * 0.8, y: box.height / 2 } });
  await dialog.getByLabel("Real distance, mm").fill("6000");
  await dialog.getByRole("button", { name: "Apply" }).click();
  await expect(dialog).toBeHidden({ timeout: 90_000 });
  await expect(detected(page)).toHaveText(/scale 1:(?!100\b)\d/, { timeout: 60_000 });

  await page.getByRole("button", { name: "Change scale" }).click();
  await setScale(page, "80");
  await expect(detected(page)).toHaveText(/scale 1:80 ·/, { timeout: 60_000 });
});
