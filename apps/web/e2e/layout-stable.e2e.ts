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
    const canvas = page.locator("canvas").first();
    await expect(canvas).toBeVisible({ timeout: 90_000 });
    await expect(page.getByRole("button", { name: "Model info" })).toBeVisible({ timeout: 90_000 });
    // sample the canvas size and the page's scroll height on every frame until the last success toast has gone
    await page.evaluate(() => {
      const seen = new Set<string>();
      (window as unknown as { __seen: Set<string> }).__seen = seen;
      const c = document.querySelector("canvas")!;
      const tick = () => {
        const r = c.getBoundingClientRect();
        seen.add(`${Math.round(r.width)}x${Math.round(r.height)} scroll=${document.documentElement.scrollHeight - innerHeight}`);
        requestAnimationFrame(tick);
      };
      tick();
    });
    const toasts = page.getByRole("status", { name: "Job notifications" });
    await expect(toasts).toContainText("Done", { timeout: 15_000 }); // a toast is on screen while the layout is sampled
    await expect(toasts).not.toContainText("Done", { timeout: 30_000 });
    const seen = await page.evaluate(() => [...(window as unknown as { __seen: Set<string> }).__seen]);
    expect(seen).toHaveLength(1);
    expect(seen[0]).toMatch(/scroll=0$/);
    await ctx.close();
  });
