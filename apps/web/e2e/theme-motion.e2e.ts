import { expect, test, type Page } from "@playwright/test";

// The theme switch eases (~400 ms) instead of snapping: a circular reveal with the View Transitions API, a cross-fade of the
// colour tokens without it, nothing at all with prefers-reduced-motion.
const bg = (page: Page) => page.evaluate(() => getComputedStyle(document.body).backgroundColor);
const open = async (page: Page, reduced = false) => {
  await page.emulateMedia({ colorScheme: "light", reducedMotion: reduced ? "reduce" : "no-preference" });
  await page.goto("/app");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light", { timeout: 30_000 });
};

test("theme motion: a circular reveal grows from the toggle", async ({ page }) => {
  await open(page);
  await page.evaluate(() => {
    (window as unknown as { __a: unknown[] }).__a = [];
    const orig = Element.prototype.animate;
    Element.prototype.animate = function (this: Element, ...a: Parameters<Element["animate"]>) {
      (window as unknown as { __a: unknown[] }).__a.push(a[1]);
      return orig.apply(this, a);
    };
  });
  await page.getByRole("button", { name: "Theme: light" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect.poll(() => page.evaluate(() => (window as unknown as { __a: { pseudoElement?: string; duration?: number }[] }).__a.find((o) => o?.pseudoElement === "::view-transition-new(root)")?.duration)).toBeGreaterThanOrEqual(350);
  await expect(page.locator("html")).not.toHaveAttribute("data-theming", /.*/, { timeout: 5_000 });
});

test("theme motion: without the View Transitions API the page cross-fades", async ({ page }) => {
  await page.addInitScript(() => { Object.defineProperty(document, "startViewTransition", { value: undefined }); });
  await open(page);
  const from = await bg(page);
  // every colour the body shows over the next second, sampled per frame in the page (a poll from here could miss the fade)
  await page.evaluate(() => {
    const w = window as unknown as { __c: Set<string>; __done: boolean };
    w.__c = new Set();
    const t0 = performance.now();
    const tick = () => {
      w.__c.add(getComputedStyle(document.body).backgroundColor);
      if (performance.now() - t0 < 1000) requestAnimationFrame(tick);
      else w.__done = true;
    };
    tick();
  });
  await page.getByRole("button", { name: "Theme: light" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect.poll(() => page.evaluate(() => (window as unknown as { __done: boolean }).__done), { timeout: 5_000 }).toBe(true);
  const seen = await page.evaluate(() => [...(window as unknown as { __c: Set<string> }).__c]);
  const to = await bg(page);
  expect(to).not.toBe(from);
  expect(seen.filter((c) => c !== from && c !== to).length).toBeGreaterThan(0); // in-between colours were painted
  await expect(page.locator("html")).not.toHaveAttribute("data-theming", /.*/);
});

test("theme motion: reduced motion switches at once", async ({ page }) => {
  await open(page, true);
  await page.getByRole("button", { name: "Theme: light" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(page.locator("html")).not.toHaveAttribute("data-theming", /.*/);
  expect(await bg(page)).toBe("rgb(23, 24, 26)");
});
