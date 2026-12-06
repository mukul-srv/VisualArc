import { expect, test } from "@playwright/test";
import { expectNoA11yViolations } from "./a11y";

test.use({ storageState: { cookies: [], origins: [] } });

test("the free demo lists rooms, provenance and issues without an account", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/demo");
  await expect(page.getByText("Model ready")).toBeVisible({ timeout: 60_000 });
  await expect(page.getByRole("button", { name: "Walk" })).toHaveAttribute("aria-disabled", "true");
  await expect(page.getByText("0 blocking")).toBeVisible();
  await page.getByRole("complementary", { name: "Explorer" }).getByRole("button", { name: "MAJLIS" }).click();
  const inspector = page.getByRole("complementary", { name: "Inspector" });
  await expect(inspector.getByRole("heading", { name: /MAJLIS/ })).toBeVisible();
  await expectNoA11yViolations(page);
  await inspector.getByRole("tab", { name: "Provenance" }).click();
  for (const words of ["from your drawing", "set by you", "typical value", "worked out by us"]) {
    await expect(inspector.getByRole("listitem").filter({ hasText: words })).toBeVisible();
  }
  expect(errors).toEqual([]);
});

test("at 390 px the Inspector sheet opens and Escape closes it", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/demo");
  await expect(page.getByText("Model ready")).toBeVisible({ timeout: 60_000 });
  const tab = page.getByRole("tab", { name: "Properties" });
  await expect(tab).toBeHidden();
  await page.getByRole("button", { name: "Inspector", exact: true }).click();
  await expect(tab).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(tab).toBeHidden();
});
