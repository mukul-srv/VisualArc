import { expect, test, type Locator, type Page } from "@playwright/test";
import { createProject, openDock, viewerReady } from "./helpers";

const SHOTS = process.env.TOUR_SHOTS; // a folder: also save screenshots there

// The room tour and saved viewpoints: owner on a desktop, then the same project through a read-only link.
const loaded = (page: Page) => expect(viewerReady(page)).toBeVisible({ timeout: 90_000 });
const exit = (page: Page) => page.getByRole("button", { name: "Exit walk" }); // the dock shows it instead of Walk while walking

test("a tour starts, pauses and stops; views are saved, visited and deleted", async ({ page, browser }) => {
  test.setTimeout(300_000);
  const id = await createProject(page, `tour-${Date.now()}`, "fixture_openings.dxf"); // rooms joined by doors
  await page.goto(`/viewer?project=${id}`);
  await loaded(page);
  const walk = page.getByRole("button", { name: "Walk", exact: true });
  const tour = page.getByRole("group", { name: "Room tour" });
  const status = tour.getByRole("status");

  await (await openDock(page, "Tools")).getByRole("button", { name: "Start tour" }).click(); // the menu closes after it
  await expect(exit(page)).toBeVisible();
  await expect(status).toHaveText("Touring");
  await tour.getByRole("button", { name: "Pause tour" }).click();
  await expect(status).toHaveText("Tour paused");
  await tour.getByRole("button", { name: "Resume tour" }).press("Enter"); // pressing a button is not manual walking
  await expect(status).toHaveText("Touring");
  await page.keyboard.press("w");
  await expect(status).toHaveText("Tour paused");
  await tour.getByRole("button", { name: "Resume tour" }).click();
  await page.evaluate(() => window.dispatchEvent(new Event("blur"))); // focus lost
  await expect(status).toHaveText("Tour paused");
  await tour.getByRole("button", { name: "Resume tour" }).click();
  if (SHOTS) {
    // let the tour move on for a while (frames, not time): a still for a person to look at, nothing is asserted on it
    await page.evaluate(() => new Promise<void>((done) => {
      let left = 50; // the loop caps a frame at 50 ms: about 3 m of tour
      const next = () => (--left ? requestAnimationFrame(next) : done());
      next();
    }));
    await tour.getByRole("button", { name: "Pause tour" }).click();
    await page.screenshot({ path: `${SHOTS}/tour-desktop.png` });
  }
  await tour.getByRole("button", { name: "Stop tour" }).click();
  await expect(tour).toHaveCount(0);
  await expect(exit(page)).toBeVisible(); // stopping the tour leaves you walking

  await openDock(page, "Tools");
  await expect(page.getByRole("button", { name: "Start tour" })).toBeVisible(); // offered again
  await page.getByText("Saved views (0)").click();
  await page.getByLabel("View name").fill("Sofa wall"); // its w, a and e must be typed, not walked
  await page.getByRole("button", { name: "Save view" }).click();
  await expect(page.getByText("Saved views (1)")).toBeVisible();
  await expect(page.getByLabel("View name")).toHaveValue("");

  await exit(page).click();
  await expect(walk).not.toHaveAttribute("aria-pressed"); // an action, not a toggle (E-5)
  await openDock(page, "Tools");
  await page.getByRole("button", { name: "Go to Sofa wall" }).click();
  await expect(exit(page)).toBeVisible();

  // a read-only link lists and visits, nothing more; with reduced motion the tour jumps room by room
  await page.goto(`/projects/${id}`);
  await page.getByRole("tab", { name: "Sharing" }).click();
  await page.getByRole("button", { name: "Create read-only link" }).click();
  const link = new URL(await page.getByLabel("Share link").inputValue(), page.url()).toString();
  const ctx = await browser.newContext({ storageState: { cookies: [], origins: [] }, viewport: { width: 400, height: 800 }, hasTouch: true, isMobile: true, reducedMotion: "reduce" });
  const shared = await ctx.newPage();
  await shared.goto(link);
  await loaded(shared);
  await openDock(shared, "More"); // a phone: the bar is Walk, View, Scene and More
  await shared.getByText("Saved views (1)").click();
  await expect(shared.getByRole("button", { name: /^Delete view/ })).toHaveCount(0);
  await shared.getByRole("button", { name: "Go to Sofa wall" }).click();
  await expect(exit(shared)).toBeVisible();
  await expect(shared.getByLabel("View name")).toHaveCount(0);
  const rooms = shared.getByRole("group", { name: "Room tour" });
  await openDock(shared, "More");
  await shared.getByRole("button", { name: "Start tour" }).click();
  await expect(rooms.getByRole("status")).toContainText(/^Room 1 of [2-9]/);
  await rooms.getByRole("button", { name: "Next room" }).click();
  await expect(rooms.getByRole("status")).toContainText(/^Room 2 of/);
  await expect(rooms.getByRole("button", { name: "Pause tour" })).toHaveCount(0);
  // upright phone: neither panel reaches the stick or Exit
  const box = async (l: Locator) => (await l.boundingBox())!;
  for (const low of [shared.getByRole("group", { name: "Walk stick" }), exit(shared)])
    expect((await box(rooms)).y + (await box(rooms)).height).toBeLessThanOrEqual((await box(low)).y);
  if (SHOTS) await shared.screenshot({ path: `${SHOTS}/tour-phone-400.png` });
  await ctx.close();

  await page.goto(`/viewer?project=${id}`);
  await loaded(page);
  await openDock(page, "Tools");
  await page.getByText("Saved views (1)").click();
  await page.getByRole("button", { name: "Delete view Sofa wall" }).click();
  await expect(page.getByText("Saved views (0)")).toBeVisible();
});
