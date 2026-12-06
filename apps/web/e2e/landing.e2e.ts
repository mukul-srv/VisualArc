import { expect, test } from "@playwright/test";
import { expectNoA11yViolations } from "./a11y";

test.use({ storageState: { cookies: [], origins: [] } });

test("a visitor without an account opens the demo from the landing page", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1, name: "See your home before it's built." })).toBeVisible();
  await expectNoA11yViolations(page);
  await page.getByRole("link", { name: "Try the free demo" }).first().click();
  await expect(page).toHaveURL(/\/demo$/);
  await expect(page.getByText("Model ready")).toBeVisible({ timeout: 60_000 });
  expect(errors).toEqual([]);
});
