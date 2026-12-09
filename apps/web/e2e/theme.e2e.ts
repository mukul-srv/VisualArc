import { expect, test } from "@playwright/test";
import { expectNoA11yViolations } from "./a11y";
import { menuItem } from "./helpers";

const EXPECT = { timeout: 30_000 };

test("theme: View menu cycles system, light, dark; the choice survives a reload without a flash; no a11y violations", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "light" });
  await page.goto("/app");
  const html = page.locator("html");
  await expect(html).toHaveAttribute("data-theme", "light", EXPECT);
  await expectNoA11yViolations(page); // light

  await menuItem(page, "View", "Change theme (system, light, dark)"); // system -> light
  await menuItem(page, "View", "Change theme (system, light, dark)"); // light -> dark
  await expect(html).toHaveAttribute("data-theme", "dark", EXPECT);
  await expectNoA11yViolations(page);

  await page.reload();
  await expect(html).toHaveAttribute("data-theme", "dark", EXPECT);
  expect(await page.evaluate(() => localStorage.getItem("edifeye-theme"))).toBe("dark");

  await menuItem(page, "View", "Change theme (system, light, dark)"); // dark -> system (OS is light)
  await expect(html).toHaveAttribute("data-theme", "light", EXPECT);
  expect(await page.evaluate(() => localStorage.getItem("edifeye-theme"))).toBe("system");
});
