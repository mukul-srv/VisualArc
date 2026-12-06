import { expect, test } from "@playwright/test";
import { expectNoA11yViolations } from "./a11y";

test.use({ storageState: { cookies: [], origins: [] } });

test("sign up from the landing pop-up, then the landing offers the dashboard", async ({ page }) => {
  await page.goto("/");
  const trigger = page.getByRole("link", { name: "Log in / Sign up" });
  const dialog = page.getByRole("dialog", { name: "Log in or sign up" });

  await trigger.click();
  await expect(dialog).toBeVisible();
  // the page behind is inert while the dialog is modal
  await expect(page.getByRole("link", { name: "Try the free demo" }).first().click({ timeout: 1000, trial: true })).rejects.toThrow();
  await expectNoA11yViolations(page);
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(trigger).toBeFocused();

  await trigger.click();
  await expect(dialog).toBeVisible();
  await page.mouse.click(5, 5); // the backdrop
  await expect(dialog).toBeHidden();

  await trigger.click();
  await dialog.getByRole("tab", { name: "Sign up" }).click();
  await dialog.getByLabel("Email").fill(`popup-${Date.now()}@e2e.test`);
  await dialog.getByLabel("Password", { exact: true }).fill("ten-chars!");
  await dialog.getByRole("button", { name: "Create account" }).click();
  await expect(page).toHaveURL(/\/app$/);
  await expect(page.getByRole("heading", { name: "My projects" })).toBeVisible();

  await page.goto("/");
  await expect(page.getByRole("link", { name: "Dashboard" })).toHaveAttribute("href", "/app");
  await expect(page.getByRole("link", { name: "Log in / Sign up" })).toHaveCount(0);
});
