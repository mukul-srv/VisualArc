import { expect, test, type Page } from "@playwright/test";
import { changed, createProject, still, touch, viewerReady } from "./helpers";

// Walk mode on a phone, through a read-only link: stick, second-finger look, taps and Exit, upright and sideways.
async function layout(page: Page) {
  const { width, height } = page.viewportSize()!;
  const boxes = await Promise.all(
    [page.getByRole("group", { name: "Walk stick" }), page.getByRole("button", { name: "Exit walk" }), page.getByTestId("fps")].map(async (l) => (await l.boundingBox())!),
  );
  for (const b of boxes) {
    expect(b.x).toBeGreaterThanOrEqual(0);
    expect(b.y).toBeGreaterThanOrEqual(0);
    expect(b.x + b.width).toBeLessThanOrEqual(width);
    expect(b.y + b.height).toBeLessThanOrEqual(height);
  }
  boxes.forEach((a, i) =>
    boxes.slice(i + 1).forEach((b) => expect(a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height).toBe(false)),
  );
}

test("a shared model is walked by touch", async ({ page, browser }) => {
  test.setTimeout(240_000);
  await createProject(page, `phone-${Date.now()}`);
  await page.getByRole("tab", { name: "Sharing" }).click();
  await page.getByRole("button", { name: "Create read-only link" }).click();
  const link = new URL(await page.getByLabel("Share link").inputValue(), page.url());
  link.searchParams.set("fps", "");

  const ctx = await browser.newContext({ storageState: { cookies: [], origins: [] }, viewport: { width: 400, height: 800 }, hasTouch: true, isMobile: true });
  const phone = await ctx.newPage();
  await phone.goto(link.toString());
  await expect(viewerReady(phone)).toBeVisible({ timeout: 90_000 });
  const walk = phone.getByRole("button", { name: "Walk", exact: true });
  await walk.tap();
  const stick = phone.getByRole("group", { name: "Walk stick" });
  await expect(stick).toBeVisible();
  await expect(phone.getByText(/^Stick moves/)).toBeVisible();
  await expect(phone.getByTestId("fps")).toHaveText(/^\d+ fps$/);
  await layout(phone);

  const cdp = await ctx.newCDPSession(phone);
  const box = (await stick.boundingBox())!;
  const centre = { x: box.x + box.width / 2, y: box.y + box.height / 2, id: 1 };

  // looking: a drag downwards brings the floor into view
  let before = await still(phone);
  await touch(cdp, "touchStart", [{ x: 200, y: 350, id: 3 }]);
  await touch(cdp, "touchMove", [{ x: 200, y: 470, id: 3 }]);
  await touch(cdp, "touchEnd", []);
  await changed(phone, before);

  // a tap on the floor walks there, then stops by itself
  before = await still(phone);
  await phone.touchscreen.tap(200, 640);
  await changed(phone, before);

  // the stick walks (backwards: the way just came is clear), a second finger looks meanwhile, a cancelled touch stops both
  before = await still(phone);
  const back = { ...centre, y: centre.y + 50 };
  await touch(cdp, "touchStart", [centre]);
  await touch(cdp, "touchMove", [back]);
  await changed(phone, before);
  await touch(cdp, "touchStart", [back, { x: 200, y: 450, id: 2 }]);
  await touch(cdp, "touchMove", [back, { x: 330, y: 450, id: 2 }]);
  await touch(cdp, "touchCancel", []);
  await still(phone);

  expect(await phone.evaluate(() => [window.scrollX, window.scrollY, window.visualViewport!.scale])).toEqual([0, 0, 1]);

  await phone.setViewportSize({ width: 780, height: 360 });
  await expect(stick).toBeVisible();
  await layout(phone);
  await phone.setViewportSize({ width: 400, height: 800 });

  await phone.getByRole("button", { name: "Exit walk" }).tap();
  await expect(stick).toHaveCount(0);
  await expect(walk).not.toHaveAttribute("aria-pressed"); // an action, not a toggle (E-5)
  await ctx.close();
});
