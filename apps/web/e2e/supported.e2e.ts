import { expect, test } from "@playwright/test";
import { expectNoA11yViolations } from "./a11y";

test.use({ storageState: { cookies: [], origins: [] } });

test("the supported-files page is public, reachable from the landing page, and passes axe", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("link", { name: "Supported files" }).first().click();
  await expect(page).toHaveURL(/\/supported$/);
  await expect(page.getByRole("heading", { level: 1, name: "Supported files" })).toBeVisible();
  await expectNoA11yViolations(page);
});
