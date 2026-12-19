import { expect, test } from "@playwright/test";
import { generateFixture } from "./helpers";

// Uploading a model must not make the workspace move: job toasts come and go, and the 3D view keeps its size (it used to
// resize, and so reframe, each time a toast arrived or left) and the page never scrolls.
for (const [name, viewport, touch] of [["desktop", { width: 1280, height: 800 }, false], ["phone", { width: 412, height: 915 }, true]] as const)
  test(`the workspace holds still while upload jobs finish, ${name}`, async ({ browser }) => {
    test.setTimeout(240_000);
    const ctx = await browser.newContext({ storageState: "e2e/.auth/owner.json", viewport, hasTouch: touch, isMobile: touch });
    const page = await ctx.newPage();
    await generateFixture(page);
    // sample the canvas size and the page's scroll height on every frame once the workspace is shown until the toast has gone,
    // and note whether a "Done" toast was ever on screen (slow machines can show and drop it, 6 s, while the page loads)
    await page.evaluate(() => {
      const w = window as unknown as { __seen: Set<string>; __done: boolean };
      w.__seen = new Set<string>();
      w.__done = false;
      const tick = () => {
        const c = document.querySelector("canvas");
        // measure only the settled workspace (the model info button is in the top bar): the first frames are the pre-layout transient
        if (c && document.querySelector('[aria-label="Model info"]')) {
          const r = c.getBoundingClientRect();
          w.__seen.add(`${Math.round(r.width)}x${Math.round(r.height)} scroll=${document.documentElement.scrollHeight - innerHeight}`);
        }
        if (document.querySelector('[role="status"][aria-label="Job notifications"]')?.textContent?.includes("Done")) w.__done = true;
        requestAnimationFrame(tick);
      };
      tick();
    });
    const canvas = page.locator("canvas").first();
    await expect(canvas).toBeVisible({ timeout: 90_000 });
    await expect(page.getByRole("button", { name: "Model info" })).toBeVisible({ timeout: 90_000 });
    const toasts = page.getByRole("status", { name: "Job notifications" });
    await expect.poll(() => page.evaluate(() => (window as unknown as { __done: boolean }).__done), { timeout: 30_000 }).toBe(true); // a toast was on screen while the layout was sampled
    await expect(toasts).not.toContainText("Done", { timeout: 30_000 });
    const seen = await page.evaluate(() => [...(window as unknown as { __seen: Set<string> }).__seen]);
    expect(seen).toHaveLength(1);
    expect(seen[0]).toMatch(/scroll=0$/);
    await ctx.close();
  });

// Saving shows the breadcrumb row, so the 3D view gets shorter at once while its canvas only follows after a debounce:
// the stale canvas used to give the panel both scrollbars (and the new tab's slide-in one to the tab strip).
for (const [name, viewport, deviceScaleFactor] of [["desktop", { width: 1366, height: 657 }, 1.25], ["narrow", { width: 911, height: 577 }, 1.5]] as const)
  test(`saving a model as a project never shows scrollbars around the 3D view, ${name}`, async ({ browser }) => {
    test.setTimeout(240_000);
    const ctx = await browser.newContext({ storageState: "e2e/.auth/owner.json", viewport, deviceScaleFactor });
    const page = await ctx.newPage();
    await generateFixture(page);
    await expect(page.getByRole("button", { name: "Model info" })).toBeVisible({ timeout: 90_000 });
    await page.getByRole("note").getByRole("button", { name: "Save as project" }).click();
    await page.getByLabel("Project name").fill(`e2e-still-${Date.now()}-${name}`);
    await page.getByRole("tabpanel").filter({ has: page.getByRole("button", { name: "Model info" }) }).evaluate((first) => {
      const seen = new Set<string>();
      (window as unknown as { __seen: Set<string> }).__seen = seen;
      const area = first.parentElement!;
      const tick = () => {
        for (const p of area.querySelectorAll('[role="tabpanel"]:not([hidden])'))
          if (p.scrollWidth > p.clientWidth || p.scrollHeight > p.clientHeight) seen.add(`panel ${p.scrollWidth - p.clientWidth},${p.scrollHeight - p.clientHeight}`);
        const strip = area.querySelector('[role="tablist"]')!.parentElement!;
        if (getComputedStyle(strip).overflowY !== "hidden" && strip.scrollHeight > strip.clientHeight) seen.add("tab strip");
        requestAnimationFrame(tick);
      };
      tick();
    });
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/projects\/[^/]+\/model$/, { timeout: 30_000 });
    await expect(page.getByRole("button", { name: "Model info" })).toBeVisible({ timeout: 90_000 });
    await expect(page.getByRole("navigation", { name: "Breadcrumb" })).toBeVisible();
    // the debounced resize is done once the canvas fills the shorter view again
    await expect.poll(() => page.locator("canvas:visible").first().evaluate((c) => c.clientWidth === c.parentElement!.clientWidth && c.clientHeight === c.parentElement!.clientHeight)).toBe(true);
    expect(await page.evaluate(() => [...(window as unknown as { __seen: Set<string> }).__seen])).toEqual([]);
    await ctx.close();
  });
