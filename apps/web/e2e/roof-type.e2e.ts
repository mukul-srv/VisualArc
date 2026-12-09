import { expect, test } from "@playwright/test";
import { createProject } from "./helpers";

test("roof type: the five-style control rebuilds the project", async ({ page }) => {
  test.setTimeout(240_000);
  await createProject(page, `roof-${Date.now()}`);
  await page.getByRole("tablist", { name: "Project sections" }).getByRole("tab", { name: "Parameters" }).click();
  const group = page.getByRole("radiogroup", { name: /Roof type/ });
  await expect(group.getByRole("radio")).toHaveCount(5, { timeout: 30_000 });
  await expect(group.getByRole("radio", { name: "Terrace" })).not.toBeChecked(); // the fifth option
  await expect(group.getByRole("radio", { name: "Gable" })).toBeChecked(); // fixture_a is a rectangle
  await group.getByRole("radio", { name: "Flat with parapet" }).check();
  await page.getByRole("button", { name: "Save and regenerate" }).click();
  await expect(page.getByText(/Regenerated every floor as version/)).toBeVisible({ timeout: 120_000 });
  await expect(group.getByRole("radio", { name: "Flat with parapet" })).toBeChecked();
});
