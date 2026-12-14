import { expect, test } from "@playwright/test";

// Baselines are per-OS (Windows Chromium); CI runs Linux, so these run locally only. Update: `npx playwright test visual --update-snapshots`.
test.skip(!!process.env.CI, "baselines are Windows-only");
test.use({ storageState: { cookies: [], origins: [] }, reducedMotion: "reduce" });

const SIZES = [
  { name: "1440", width: 1440, height: 900 },
  { name: "390", width: 390, height: 844 },
];

for (const s of SIZES) {
  test.describe(`visual ${s.name}`, () => {
    test.use({ viewport: { width: s.width, height: s.height } });

    test("landing", async ({ page }) => {
      await page.goto("/");
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      await expect(page).toHaveScreenshot(`landing-${s.name}.png`, { fullPage: true, maxDiffPixelRatio: 0.02 });
    });

    test("login", async ({ page }) => {
      await page.goto("/login");
      await page.waitForLoadState("networkidle"); // shoot after hydration: the screenshot styles the inputs
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      await expect(page).toHaveScreenshot(`login-${s.name}.png`);
    });

    test("demo workspace", async ({ page }) => {
      await page.goto("/demo");
      await expect(page.getByText("Model ready")).toBeVisible({ timeout: 60_000 });
      // the WebGL canvas is not pixel-stable: mask it, compare the shell around it
      await expect(page).toHaveScreenshot(`demo-${s.name}.png`, { mask: [page.locator("canvas")], maxDiffPixelRatio: 0.02 });
    });
  });
}
