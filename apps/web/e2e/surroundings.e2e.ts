import { expect, test } from "@playwright/test";
import { openDock } from "./helpers";

test("Surroundings switch: on and off keep the canvas rendering", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/viewer?model=demo_villa");
  await expect(page.getByRole("button", { name: "Walk" })).toBeVisible({ timeout: 60_000 });
  await openDock(page, "Scene");
  const sw = page.getByRole("button", { name: "Surroundings" });
  await expect(sw).toHaveAttribute("aria-pressed", "true"); // the house opens on its plot
  const canvas = page.locator("canvas").first();
  await expect(canvas).toBeVisible();
  expect((await canvas.boundingBox())!.width).toBeGreaterThan(100);
  await sw.click();
  await expect(sw).toHaveAttribute("aria-pressed", "false");
  await expect(canvas).toBeVisible();
  await sw.click();
  await expect(sw).toHaveAttribute("aria-pressed", "true");
  expect(errors).toEqual([]);
});
