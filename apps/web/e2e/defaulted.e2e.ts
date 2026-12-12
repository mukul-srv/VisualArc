import path from "node:path";
import { expect, test } from "@playwright/test";

// What the drawing did not give is listed in one place; a typed height and room name are kept as the user's.
test("name a room and change a wall height in place, kept after reload", async ({ page }) => {
  await page.goto("/new");
  await page.getByLabel("Floor plan file").setInputFiles(path.resolve(__dirname, "../../../fixtures/input/fixture_a.dxf"));
  await page.getByRole("button", { name: "Check my plan", exact: true }).click({ timeout: 180_000 });
  await page.getByRole("button", { name: "Create 3D model" }).click({ timeout: 180_000 });
  await expect(page).toHaveURL(/\/app\/models\//, { timeout: 180_000 });
  const gid = page.url().split("/app/models/")[1].split(/[?#]/)[0];

  await page.goto("/app");
  const mine = page.getByRole("list", { name: "Unsaved models" }).getByRole("listitem").filter({ has: page.locator(`a[href$="/app/models/${gid}"]`) });
  await mine.getByRole("button", { name: "Save as project" }).click();
  await page.getByLabel("Project name").fill(`Defaulted ${Date.now()}`);
  await page.getByRole("button", { name: "Create project" }).click();

  // phone width: the list and its fields stay on screen
  await page.setViewportSize({ width: 400, height: 800 });
  const group = page.locator("details.defaulted");
  await group.getByText(/^Defaulted \(\d+\)$/).click({ timeout: 60_000 });
  const room = group.getByRole("textbox", { name: /^Name for Room 1,/ });
  await room.fill("Studio");
  const box = (await room.boundingBox())!;
  expect(box.x + box.width).toBeLessThanOrEqual(400);
  await group.getByRole("form", { name: /^Unnamed rooms,/ }).getByRole("button", { name: "Save names" }).click();
  await expect(room).toHaveCount(0, { timeout: 180_000 });

  const height = group.getByRole("textbox", { name: "Wall height, mm" });
  await height.fill("3100");
  await group.getByRole("button", { name: "Save values" }).click();
  await expect(height).toHaveCount(0, { timeout: 180_000 });

  await page.reload();
  await group.getByText(/^Defaulted \(\d+\)$/).click({ timeout: 60_000 });
  await expect(group.getByRole("textbox", { name: "Ceiling height, mm" })).toBeVisible();
  await expect(height).toHaveCount(0);
  await expect(room).toHaveCount(0); // the name replayed over the rebuild: no longer defaulted

  await page.getByRole("tablist", { name: "Project sections" }).getByRole("tab", { name: "Parameters" }).click();
  const input = page.locator("#param-wall_height");
  await expect(input).toHaveValue("3100");
  await expect(page.getByRole("row").filter({ has: input })).toContainText("set by you");
});
