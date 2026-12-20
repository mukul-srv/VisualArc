import { expect, test } from "@playwright/test";

// Logged-out context; each test makes its own user so the shared owner/viewer names stay untouched.
test.use({ storageState: { cookies: [], origins: [] } });

test("profile display name saves and survives a reload", async ({ page }) => {
  const email = `qa-profile-${Date.now()}@e2e.test`;
  const reg = await page.request.post("/api/v1/auth/register", { data: { email, password: "ten-chars!!", display_name: "Before Name", consent: true } });
  expect(reg.status()).toBe(201);
  await page.goto("/app/profile");
  await expect(page.getByRole("heading", { name: "Profile" })).toBeVisible();
  await page.getByLabel("Display name").fill("Renamed QA User");
  await page.getByRole("button", { name: "Save name" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Name updated." })).toBeVisible();
  await page.reload();
  await expect(page.getByLabel("Display name")).toHaveValue("Renamed QA User");
  await expect(page.getByText("Renamed QA User", { exact: true }).first()).toBeVisible();
});

test("login page shows the OAuth error from ?error=", async ({ page }) => {
  await page.goto("/login?error=email_exists");
  await expect(page.getByRole("alert").filter({ hasText: /\S/ })).toHaveText("An account with this email exists. Sign in with your password.");
  await page.goto("/login?error=no_verified_email");
  await expect(page.getByRole("alert").filter({ hasText: /\S/ })).toHaveText("The provider did not share a verified email address.");
  await page.goto("/login?error=something_else");
  await expect(page.getByRole("alert").filter({ hasText: /\S/ })).toHaveText("Sign-in with that provider did not finish. Try again.");
});

test("Continue with Google goes to the API's Google login", async ({ page }) => {
  // The scratch API has no Google credentials, so offer the provider; the click is only checked, never followed.
  await page.route("**/api/v1/auth/providers", (r) => r.fulfill({ json: { google: true, github: false } }));
  const asked: string[] = [];
  await page.route("**/api/v1/auth/oauth/google/login**", (r) => {
    asked.push(new URL(r.request().url()).pathname);
    return r.abort();
  });
  await page.goto("/login");
  await page.getByRole("link", { name: "Continue with Google" }).click();
  await expect.poll(() => asked).toEqual(["/api/v1/auth/oauth/google/login"]);
});
