import { expect, test, type Locator, type Page } from "@playwright/test";
import { viewerReady } from "./helpers";

// Phone dock menus (static model, no account): each opens fully inside the visible viewport, above the bar, clear of the
// walk controls, and scrolls inside when tall. The phone's collapsing URL bar is simulated by shrinking and restoring the height.
type Box = { x: number; y: number; width: number; height: number };
const meets = (a: Box, b: Box) => a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;

async function check(page: Page, panel: Locator, others: Locator[]) {
  const box = (await panel.boundingBox())!;
  const vv = await page.evaluate(() => ({ w: window.visualViewport!.width, h: window.visualViewport!.height }));
  expect(box.height).toBeGreaterThan(80); // not collapsed to its padding
  expect(box.x).toBeGreaterThanOrEqual(0);
  expect(box.y).toBeGreaterThanOrEqual(0);
  expect(box.x + box.width).toBeLessThanOrEqual(vv.w);
  expect(box.y + box.height).toBeLessThanOrEqual(vv.h);
  for (const o of others) if (await o.isVisible()) expect(meets(box, (await o.boundingBox())!), `overlaps ${await o.evaluate((e) => e.getAttribute("aria-label") ?? e.className)}`).toBe(false);
}

for (const [w, h] of [[360, 740], [412, 915]])
  for (const theme of ["light", "dark"])
    test(`dock menus fit at ${w}x${h}, ${theme}`, async ({ browser }) => {
      test.setTimeout(180_000);
      const ctx = await browser.newContext({ viewport: { width: w, height: h }, hasTouch: true, isMobile: true });
      await ctx.addInitScript((t) => localStorage.setItem("edifeye-theme", t), theme);
      const page = await ctx.newPage();
      await page.goto("/viewer?model=demo_villa&fps");
      await expect(viewerReady(page)).toBeVisible({ timeout: 90_000 });
      const bar = page.getByRole("toolbar", { name: "Viewer tools" });
      for (const walking of [false, true]) {
        if (walking) {
          await page.getByRole("button", { name: "Walk", exact: true }).tap();
          await expect(page.getByRole("group", { name: "Walk stick" })).toBeVisible();
        }
        for (const name of walking ? ["View", "More"] : ["View", "Scene", "More"])
          for (const bump of [0, 56, 0]) { // URL bar shown, then hidden (taller), then shown again
            await page.setViewportSize({ width: w, height: h + bump });
            const trigger = bar.getByRole("button", { name, exact: true });
            if ((await trigger.getAttribute("aria-expanded")) !== "true") await trigger.tap();
            const panel = bar.getByRole("group", { name, exact: true });
            await expect(panel).toBeVisible();
            await check(page, panel, [bar, page.getByTestId("fps"), page.getByRole("group", { name: "Walk stick" }), page.getByRole("button", { name: "Exit walk" })]);
            if (bump === 0) await page.screenshot({ path: `e2e-results/dock-${w}-${theme}-${walking ? "walk" : "view"}-${name}.png` });
          }
        await page.keyboard.press("Escape");
      }
      await ctx.close();
    });
