import { expect, test } from "@playwright/test";

test.use({ storageState: { cookies: [], origins: [] } });

test("sign-up needs consent; the data downloads and the account deletes from the profile", async ({ page }) => {
  await page.goto("/register");
  const email = `erase-${Date.now()}@e2e.test`;
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill("ten-chars!!");
  const consent = page.getByRole("checkbox", { name: /I am 18/ });
  await expect(consent).not.toBeChecked();
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page).toHaveURL(/\/register/); // the browser holds the form until the box is ticked
  await consent.check();
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page).toHaveURL(/\/app$/, { timeout: 90_000 }); // the first visit compiles the route in dev

  await page.goto("/app/profile");
  const mails = page.getByRole("checkbox", { name: "Email me about my homes" });
  await expect(mails).toBeChecked();
  await mails.click();
  await expect(page.getByText("Saved.")).toBeVisible();
  await page.reload();
  await expect(mails).not.toBeChecked(); // the choice is stored with the account
  const download = page.waitForEvent("download");
  await page.getByRole("link", { name: "Download my data" }).click();
  expect((await download).suggestedFilename()).toBe("edifeye-my-data.zip");

  await page.getByRole("button", { name: "Delete account" }).click();
  const dialog = page.getByRole("alertdialog", { name: "Delete account" });
  await dialog.getByLabel("Your password").fill("ten-chars!!"); // deleting needs proof of the password
  await dialog.getByRole("button", { name: "Delete account" }).click();
  await expect(page).toHaveURL("/", { timeout: 30_000 });
  expect(await (await page.request.get("/api/v1/auth/me")).json()).toBeNull();
});

test("the notice and terms are public and linked from login and the landing footer", async ({ page }) => {
  for (const from of ["/login", "/"]) {
    await page.goto(from);
    await expect(page.locator('a[href="/privacy"]').first()).toBeAttached();
    await expect(page.locator('a[href="/terms"]').first()).toBeAttached();
  }
  await page.goto("/privacy");
  await expect(page.getByRole("heading", { level: 1, name: "Privacy notice" })).toBeVisible();
  await page.goto("/terms");
  await expect(page.getByRole("heading", { level: 1, name: "Terms" })).toBeVisible();
});
