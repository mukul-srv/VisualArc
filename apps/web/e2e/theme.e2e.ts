import { expect, test } from "@playwright/test";
import { expectNoA11yViolations } from "./a11y";
import { menuItem } from "./helpers";

const EXPECT = { timeout: 30_000 };
const KEY = "edifeye-theme";

test("theme: View menu flips light and dark; the choice survives a reload without a flash; no a11y violations", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "light" });
  await page.goto("/app");
  const html = page.locator("html");
  await expect(html).toHaveAttribute("data-theme", "light", EXPECT); // first visit: the OS look, once
  await expect(page.getByText("Loading…")).toHaveCount(0, EXPECT); // the lists land first, or the scan reads them arriving
  await expectNoA11yViolations(page); // light

  await menuItem(page, "View", "Change theme (light, dark)"); // light -> dark
  await expect(html).toHaveAttribute("data-theme", "dark", EXPECT);
  await expectNoA11yViolations(page);

  await page.reload();
  await expect(html).toHaveAttribute("data-theme", "dark", EXPECT);
  expect(await page.evaluate((k) => localStorage.getItem(k), KEY)).toBe("dark");

  await menuItem(page, "View", "Change theme (light, dark)"); // dark -> light, not "system"
  await expect(html).toHaveAttribute("data-theme", "light", EXPECT);
  expect(await page.evaluate((k) => localStorage.getItem(k), KEY)).toBe("light");
});

test("theme: the top bar button is a two-state toggle and names the current look", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "light" });
  await page.goto("/app");
  await page.getByRole("button", { name: "Theme: light" }).click(); // -> dark
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark", EXPECT);
  await page.getByRole("button", { name: "Theme: dark" }).click(); // -> light
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light", EXPECT);
  await expect(page.getByRole("button", { name: /^Theme: system/ })).toHaveCount(0);
});

test("theme: an old stored 'system' becomes the look it resolved to", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await page.goto("/app");
  await page.evaluate((k) => localStorage.setItem(k, "system"), KEY);
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark", EXPECT);
  expect(await page.evaluate((k) => localStorage.getItem(k), KEY)).toBe("dark");
});
